// SPDX-License-Identifier: AGPL-3.0-or-later
//! Audio capture: microphone ("me") and system audio ("them"), resampled to
//! 16 kHz mono s16le and sent as 50 ms frames to the backend (SPEC §8, D6, D24).
//!
//! All OS-specific code is in one module per OS (`windows.rs`, `macos.rs`),
//! each exposing `list_devices()` and `open()`. Everything here is shared.

pub mod dsp;
pub mod sink;

#[cfg_attr(target_os = "windows", path = "windows.rs")]
#[cfg_attr(target_os = "macos", path = "macos.rs")]
mod platform;

pub use platform::list_devices;

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::mpsc::{self, RecvTimeoutError};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use serde::Serialize;

use dsp::{Framer, Resampler, SAMPLE_RATE};
use sink::Sink;

#[derive(Serialize, Clone, Debug)]
pub struct DeviceInfo {
    pub id: String,
    pub name: String,
    pub is_default: bool,
}

#[derive(Serialize, Clone, Debug)]
pub struct DeviceList {
    pub inputs: Vec<DeviceInfo>,
    pub outputs: Vec<DeviceInfo>,
}

/// `start_capture` argument: device ids from `list_devices`; `None` skips that stream.
#[derive(Debug)]
pub struct CaptureRequest {
    pub mic: Option<String>,
    pub system: Option<String>,
}

/// Payload of the `capture-state` event.
#[derive(Serialize, Clone, Debug)] // Clone: required by tauri::Emitter
pub struct CaptureState {
    pub capturing: bool,
    pub me_level: f32,
    pub them_level: f32,
    pub error: Option<String>,
}

/// Where frames go: the backend, or WAV files in a directory (dev check).
#[derive(Clone, Debug)]
pub enum Target {
    Backend { port: u16 },
    WavDir(PathBuf),
}

impl Target {
    /// Backend on `WINGLINE_PORT` (default 8765), same as the UI uses.
    pub fn backend_from_env() -> Self {
        let port = std::env::var("WINGLINE_PORT")
            .ok()
            .and_then(|p| p.parse().ok())
            .unwrap_or(8765);
        Target::Backend { port }
    }
}

/// An open device: mono f32 buffers at `rate`, until `_guard` is dropped.
struct Source {
    rate: u32,
    rx: mpsc::Receiver<Vec<f32>>,
    _guard: Box<dyn std::any::Any>,
}

/// Shared between the worker threads, the ticker and `stop`.
#[derive(Default)]
struct Shared {
    stop: AtomicBool,
    error: Mutex<Option<String>>,
    me_level: AtomicU32,
    them_level: AtomicU32,
}

impl Shared {
    /// Stop the whole session with an error. Ignored once stopping (by
    /// `stop()` or an earlier error), so a normal stop reports `error: null`.
    fn fail(&self, msg: String) {
        let mut err = self.error.lock().unwrap();
        if !self.stop.swap(true, Ordering::SeqCst) {
            *err = Some(msg);
        }
    }

    fn state(&self, capturing: bool) -> CaptureState {
        CaptureState {
            capturing,
            me_level: f32::from_bits(self.me_level.load(Ordering::Relaxed)),
            them_level: f32::from_bits(self.them_level.load(Ordering::Relaxed)),
            error: self.error.lock().unwrap().clone(),
        }
    }
}

/// A running capture. Drop or `stop()` ends it; all threads are joined.
pub struct Session {
    shared: Arc<Shared>,
    ticker: Option<JoinHandle<()>>,
}

impl Session {
    /// Open each requested stream (fails fast if a device or the backend socket
    /// can't be opened), then report `CaptureState` every 100 ms via `on_state`
    /// until stopped. The last report has `capturing: false`.
    pub fn start(
        req: CaptureRequest,
        target: Target,
        on_state: impl Fn(CaptureState) + Send + 'static,
    ) -> Result<Session, String> {
        let streams: Vec<(&'static str, String)> = [("me", req.mic), ("them", req.system)]
            .into_iter()
            .filter_map(|(s, id)| id.map(|id| (s, id)))
            .collect();
        if streams.is_empty() {
            return Err("choose a microphone, system audio, or both".into());
        }

        let shared = Arc::new(Shared::default());
        let mut workers = Vec::new();
        let mut startup = Ok(());
        for (speaker, id) in streams {
            let (ready_tx, ready_rx) = mpsc::channel();
            let (sh, tg) = (shared.clone(), target.clone());
            workers.push(thread::spawn(move || {
                run_stream(speaker, &id, tg, sh, ready_tx)
            }));
            if let Err(e) = ready_rx
                .recv()
                .unwrap_or_else(|_| Err("capture thread died".into()))
            {
                startup = Err(e);
                break;
            }
        }
        if let Err(e) = startup {
            shared.stop.store(true, Ordering::SeqCst);
            workers.into_iter().for_each(|w| drop(w.join()));
            return Err(e);
        }

        let sh = shared.clone();
        let ticker = thread::spawn(move || {
            while !sh.stop.load(Ordering::SeqCst) {
                on_state(sh.state(true));
                thread::sleep(Duration::from_millis(100));
            }
            workers.into_iter().for_each(|w| drop(w.join()));
            sh.me_level.store(0, Ordering::Relaxed);
            sh.them_level.store(0, Ordering::Relaxed);
            on_state(sh.state(false));
        });
        Ok(Session {
            shared,
            ticker: Some(ticker),
        })
    }

    /// True once stopped by `stop()` or by an error.
    pub fn finished(&self) -> bool {
        self.shared.stop.load(Ordering::SeqCst)
    }

    pub fn stop(mut self) {
        self.shutdown();
    }

    fn shutdown(&mut self) {
        self.shared.stop.store(true, Ordering::SeqCst);
        if let Some(t) = self.ticker.take() {
            let _ = t.join();
        }
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        self.shutdown();
    }
}

/// One stream: sink first (so a missing backend fails before the device opens),
/// then the device; then resample, frame and send until stopped.
fn run_stream(
    speaker: &'static str,
    id: &str,
    target: Target,
    shared: Arc<Shared>,
    ready: mpsc::Sender<Result<(), String>>,
) {
    let level = if speaker == "me" {
        &shared.me_level
    } else {
        &shared.them_level
    };
    let opened = (|| -> Result<_, String> {
        let sink = match &target {
            Target::Backend { port } => Sink::connect(*port, speaker)?,
            Target::WavDir(dir) => Sink::wav(&dir.join(format!("{speaker}.wav")))?,
        };
        Ok((sink, platform::open(id, speaker == "them", shared.clone())?))
    })();
    let (mut sink, source) = match opened {
        Ok(v) => {
            let _ = ready.send(Ok(()));
            v
        }
        Err(e) => {
            let _ = ready.send(Err(format!("{speaker}: {e}")));
            return;
        }
    };

    let mut resampler = Resampler::new(source.rate, SAMPLE_RATE);
    let mut framer = Framer::default();
    let mut out = Vec::new();
    while !shared.stop.load(Ordering::SeqCst) {
        let mono = match source.rx.recv_timeout(Duration::from_millis(100)) {
            Ok(m) => m,
            Err(RecvTimeoutError::Timeout) => continue,
            Err(RecvTimeoutError::Disconnected) => {
                shared.fail(format!("{speaker}: audio device stopped"));
                break;
            }
        };
        out.clear();
        resampler.process(&mono, &mut out);
        for frame in framer.push(&out) {
            level.store(dsp::rms(&frame).to_bits(), Ordering::Relaxed);
            if let Err(e) = sink.send(dsp::to_s16le(&frame)) {
                shared.fail(format!("{speaker}: {e}"));
                break;
            }
        }
    }
    drop(source); // stops the device before the socket closes
    sink.close();
}
