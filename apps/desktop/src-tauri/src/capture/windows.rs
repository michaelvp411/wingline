// SPDX-License-Identifier: AGPL-3.0-or-later
//! Windows: WASAPI shared mode for the mic, WASAPI loopback on a render
//! endpoint for system audio. Windows converts to 16 kHz mono f32 for us
//! (AUTOCONVERTPCM + SRC_DEFAULT_QUALITY), so the resampler is a pass-through here.

use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Arc};
use std::thread::{self, JoinHandle};

use wasapi::{Device, DeviceEnumerator, Direction, SampleType, StreamMode, WaveFormat};

use super::dsp::SAMPLE_RATE;
use super::{DeviceInfo, DeviceList, Shared, Source};

fn devices(dir: Direction) -> Result<Vec<DeviceInfo>, String> {
    let e = DeviceEnumerator::new().map_err(|e| e.to_string())?;
    let default = e.get_default_device(&dir).and_then(|d| d.get_id()).ok();
    let coll = e.get_device_collection(&dir).map_err(|e| e.to_string())?;
    Ok((&coll)
        .into_iter()
        .filter_map(|d| {
            let d: Device = d.ok()?;
            let id = d.get_id().ok()?;
            Some(DeviceInfo {
                is_default: Some(&id) == default.as_ref(),
                name: d.get_friendlyname().unwrap_or_else(|_| id.clone()),
                id,
            })
        })
        .collect())
}

pub fn list_devices() -> Result<DeviceList, String> {
    let _ = wasapi::initialize_mta();
    Ok(DeviceList {
        inputs: devices(Direction::Capture)?,
        outputs: devices(Direction::Render)?,
    })
}

/// Stops and joins the capture thread on drop.
struct Guard(Arc<AtomicBool>, Option<JoinHandle<()>>);

impl Drop for Guard {
    fn drop(&mut self) {
        self.0.store(true, Ordering::SeqCst);
        if let Some(h) = self.1.take() {
            let _ = h.join();
        }
    }
}

pub fn open(id: &str, _system: bool, shared: Arc<Shared>) -> Result<Source, String> {
    let (tx, rx) = mpsc::sync_channel(64);
    let (ready_tx, ready_rx) = mpsc::channel();
    let stop = Arc::new(AtomicBool::new(false));
    let (id, st) = (id.to_string(), stop.clone());
    let handle = thread::spawn(move || {
        let mut started = false;
        if let Err(e) = capture(&id, tx, &st, &ready_tx, &mut started) {
            let msg = format!("{id}: {e}");
            // Before start: `open` returns it. After: it stops the session.
            if !started {
                let _ = ready_tx.send(Err(msg));
            } else {
                shared.fail(msg);
            }
        }
    });
    let guard = Guard(stop, Some(handle));
    ready_rx
        .recv()
        .map_err(|_| "capture thread died".to_string())??;
    Ok(Source {
        rate: SAMPLE_RATE,
        rx,
        _guard: Box::new(guard),
    })
}

fn capture(
    id: &str,
    tx: mpsc::SyncSender<Vec<f32>>,
    stop: &AtomicBool,
    ready: &mpsc::Sender<Result<(), String>>,
    started: &mut bool,
) -> Result<(), Box<dyn std::error::Error>> {
    let _ = wasapi::initialize_mta();
    let device = DeviceEnumerator::new()?.get_device(id)?;
    let loopback = device.get_direction() == Direction::Render;
    let mut client = device.get_iaudioclient()?;
    let format = WaveFormat::new(32, 32, &SampleType::Float, SAMPLE_RATE as usize, 1, None);
    let (_, min_period) = client.get_device_period()?;
    let mode = StreamMode::EventsShared {
        autoconvert: true,
        buffer_duration_hns: min_period,
    };
    // Capture direction on a render endpoint = loopback.
    client.initialize_client(&format, &Direction::Capture, &mode)?;
    let event = client.set_get_eventhandle()?;
    let capture = client.get_audiocaptureclient()?;
    client.start_stream()?;
    let _ = ready.send(Ok(()));
    *started = true;

    let mut bytes = VecDeque::new();
    while !stop.load(Ordering::SeqCst) {
        if event.wait_for_event(100).is_err() {
            // Loopback delivers no packets while nothing plays. Send 100 ms of
            // silence so the stream's clock keeps moving.
            // ponytail: timer-based fill drifts slightly vs. real time; fine for
            // STT gaps, revisit if backend timestamps come from sample counts and drift shows up.
            if loopback {
                let _ = tx.try_send(vec![0.0; SAMPLE_RATE as usize / 10]);
            }
            continue;
        }
        while capture.get_next_packet_size()?.unwrap_or(0) > 0 {
            let before = bytes.len();
            let info = capture.read_from_device_to_deque(&mut bytes)?;
            if info.flags.silent {
                bytes.iter_mut().skip(before).for_each(|b| *b = 0);
            }
        }
        let n = bytes.len() / 4 * 4;
        let raw: Vec<u8> = bytes.drain(..n).collect();
        let samples = raw
            .as_chunks::<4>()
            .0
            .iter()
            .map(|b| f32::from_le_bytes(*b))
            .collect();
        // ponytail: never block the capture loop; drops are silent, count them if WER shows gaps.
        let _ = tx.try_send(samples);
    }
    client.stop_stream()?;
    Ok(())
}
