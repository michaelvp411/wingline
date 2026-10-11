// SPDX-License-Identifier: AGPL-3.0-or-later
pub mod capture;

use std::sync::Mutex;

use capture::{CaptureRequest, DeviceList, Session, Target};
use tauri::{AppHandle, Emitter, State};

#[derive(Default)]
struct Capture(Mutex<Option<Session>>);

#[tauri::command]
async fn list_audio_devices() -> Result<DeviceList, String> {
    capture::list_devices()
}

#[tauri::command]
async fn start_capture(
    app: AppHandle,
    state: State<'_, Capture>,
    mic: Option<String>,
    system: Option<String>,
) -> Result<(), String> {
    let mut slot = state.0.lock().unwrap();
    if slot.as_ref().is_some_and(|s| !s.finished()) {
        return Err("already capturing".into());
    }
    slot.take(); // join a session that ended on an error
    let session = Session::start(
        CaptureRequest { mic, system },
        Target::backend_from_env(),
        move |s| {
            let _ = app.emit("capture-state", s);
        },
    )?;
    *slot = Some(session);
    Ok(())
}

#[tauri::command]
async fn stop_capture(state: State<'_, Capture>) -> Result<(), String> {
    if let Some(s) = state.0.lock().unwrap().take() {
        s.stop();
    }
    Ok(())
}

pub fn run() {
    tauri::Builder::default()
        .manage(Capture::default())
        .invoke_handler(tauri::generate_handler![
            list_audio_devices,
            start_capture,
            stop_capture
        ])
        .run(tauri::generate_context!())
        .expect("error while running the Wingline app");
}
