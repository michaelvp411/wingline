// SPDX-License-Identifier: AGPL-3.0-or-later
//! macOS: cpal/CoreAudio for the mic; for system audio, cpal opens the default
//! output device as an input, which it implements with a CoreAudio process tap
//! plus a private aggregate device (macOS 14.6+, "System Audio Recording" permission).

use std::str::FromStr;
use std::sync::{mpsc, Arc};

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{FromSample, Sample, SampleFormat, SizedSample};

use super::{dsp, DeviceInfo, DeviceList, Shared, Source};

const SYSTEM_ID: &str = "system";

pub fn list_devices() -> Result<DeviceList, String> {
    let host = cpal::default_host();
    let default = host
        .default_input_device()
        .and_then(|d| d.id().ok())
        .map(|i| i.to_string());
    let inputs = host
        .input_devices()
        .map_err(|e| e.to_string())?
        .filter_map(|d| {
            let id = d.id().ok()?.to_string();
            let name = d
                .description()
                .map(|x| x.name().to_string())
                .unwrap_or_else(|_| d.to_string());
            Some(DeviceInfo {
                is_default: Some(&id) == default.as_ref(),
                id,
                name,
            })
        })
        .collect();
    let outputs = vec![DeviceInfo {
        id: SYSTEM_ID.into(),
        name: "System audio".into(),
        is_default: true,
    }];
    Ok(DeviceList { inputs, outputs })
}

pub fn open(id: &str, system: bool, shared: Arc<Shared>) -> Result<Source, String> {
    let host = cpal::default_host();
    let device = if system {
        // ponytail: taps the default output at start; a mid-call output switch isn't
        // followed. Listen for default-device changes if Level 3 testers hit it.
        host.default_output_device()
    } else {
        cpal::DeviceId::from_str(id)
            .ok()
            .and_then(|i| host.device_by_id(&i))
    }
    .ok_or_else(|| format!("audio device not found: {id}"))?;
    let config = if system {
        device.default_output_config()
    } else {
        device.default_input_config()
    }
    .map_err(|e| format!("{id}: {e}"))?;

    let (tx, rx) = mpsc::sync_channel(64);
    let cfg = config.config();
    let stream = match config.sample_format() {
        SampleFormat::F32 => build::<f32>(&device, cfg, tx, shared),
        SampleFormat::I16 => build::<i16>(&device, cfg, tx, shared),
        SampleFormat::I32 => build::<i32>(&device, cfg, tx, shared),
        f => return Err(format!("{id}: unsupported sample format {f}")),
    }
    .map_err(|e| format!("{id}: {e}"))?;
    stream.play().map_err(|e| format!("{id}: {e}"))?;
    Ok(Source {
        rate: config.sample_rate(),
        rx,
        _guard: Box::new(stream),
    })
}

fn build<T: SizedSample>(
    device: &cpal::Device,
    config: cpal::StreamConfig,
    tx: mpsc::SyncSender<Vec<f32>>,
    shared: Arc<Shared>,
) -> Result<cpal::Stream, cpal::Error>
where
    f32: FromSample<T>,
{
    let channels = config.channels as usize;
    device.build_input_stream(
        config,
        move |data: &[T], _: &cpal::InputCallbackInfo| {
            let f: Vec<f32> = data.iter().map(|&s| f32::from_sample(s)).collect();
            // Never block the audio thread; drop a buffer if the worker is behind.
            // ponytail: drops are silent; count them into capture-state if WER shows gaps.
            let _ = tx.try_send(dsp::downmix(&f, channels));
        },
        move |e| shared.fail(format!("audio device error: {e}")),
        None,
    )
}
