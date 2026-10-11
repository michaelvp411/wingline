// SPDX-License-Identifier: AGPL-3.0-or-later
//! Dev check for audio capture, no backend or UI needed.
//!
//!   cargo run --example capture_check            # default mic + default output, 15 s
//!   cargo run --example capture_check -- 30      # 30 s
//!   cargo run --example capture_check -- list    # just list devices
//!
//! Prints live levels and writes target/capture-check/me.wav and them.wav
//! (16 kHz mono s16le, exactly what the backend would receive).

use std::path::PathBuf;
use std::sync::mpsc;
use std::time::Duration;

use wingline_lib::capture::{list_devices, CaptureRequest, Session, Target};

fn main() -> Result<(), String> {
    let arg = std::env::args().nth(1).unwrap_or_default();
    let devices = list_devices()?;
    println!("Inputs (me):");
    for d in &devices.inputs {
        println!(
            "  {} {}  [{}]",
            if d.is_default { "*" } else { " " },
            d.name,
            d.id
        );
    }
    println!("Outputs (them):");
    for d in &devices.outputs {
        println!(
            "  {} {}  [{}]",
            if d.is_default { "*" } else { " " },
            d.name,
            d.id
        );
    }
    if arg == "list" {
        return Ok(());
    }
    let secs: u64 = arg.parse().unwrap_or(15);
    let pick = |v: &[wingline_lib::capture::DeviceInfo]| {
        v.iter()
            .find(|d| d.is_default)
            .or(v.first())
            .map(|d| d.id.clone())
    };
    let req = CaptureRequest {
        mic: pick(&devices.inputs),
        system: pick(&devices.outputs),
    };
    let dir = PathBuf::from("target").join("capture-check");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    println!(
        "Capturing {secs} s: mic={:?} system={:?}",
        req.mic, req.system
    );
    println!("Talk, and play something (e.g. a YouTube video) through the default output.");

    let (done_tx, done_rx) = mpsc::channel();
    let session = Session::start(req, Target::WavDir(dir.clone()), move |s| {
        let bar = |l: f32| "#".repeat((l * 200.0).min(30.0) as usize);
        print!(
            "\r me {:<30} them {:<30}",
            bar(s.me_level),
            bar(s.them_level)
        );
        if !s.capturing {
            println!();
            let _ = done_tx.send(s.error);
        }
    })?;
    let err = match done_rx.recv_timeout(Duration::from_secs(secs)) {
        Ok(err) => err, // stopped early on an error
        Err(_) => {
            session.stop();
            done_rx.recv().ok().flatten()
        }
    };
    if let Some(e) = err {
        return Err(e);
    }
    println!(
        "Wrote {} and {}",
        dir.join("me.wav").display(),
        dir.join("them.wav").display()
    );
    Ok(())
}
