// SPDX-License-Identifier: AGPL-3.0-or-later
//! Where a stream's 16 kHz s16le frames go: the backend WebSocket, or a WAV
//! file for the no-backend dev check.

use std::fs::File;
use std::io::{ErrorKind, Seek, SeekFrom, Write};
use std::net::TcpStream;
use std::path::Path;
use std::time::{Duration, Instant};

use tungstenite::{Message, WebSocket};

use super::dsp::SAMPLE_RATE;

#[allow(clippy::large_enum_variant)] // one per stream
pub enum Sink {
    Ws(WebSocket<TcpStream>),
    Wav(File, u32),
}

impl Sink {
    /// `ws://127.0.0.1:{port}/audio?speaker=...`. No Origin header is sent.
    pub fn connect(port: u16, speaker: &str) -> Result<Self, String> {
        let url = format!("ws://127.0.0.1:{port}/audio?speaker={speaker}");
        let tcp = TcpStream::connect(("127.0.0.1", port))
            .map_err(|e| format!("can't reach the backend at 127.0.0.1:{port}: {e}"))?;
        tcp.set_nodelay(true).ok();
        let (ws, _) = tungstenite::client(url.as_str(), tcp).map_err(|e| format!("{url}: {e}"))?;
        // Short read timeout so `poll_close` can check for a server close
        // without blocking the send loop.
        ws.get_ref()
            .set_read_timeout(Some(Duration::from_millis(1)))
            .map_err(|e| e.to_string())?;
        Ok(Sink::Ws(ws))
    }

    pub fn wav(path: &Path) -> Result<Self, String> {
        let mut f = File::create(path).map_err(|e| format!("{}: {e}", path.display()))?;
        f.write_all(&wav_header(0)).map_err(|e| e.to_string())?;
        Ok(Sink::Wav(f, 0))
    }

    pub fn send(&mut self, pcm: Vec<u8>) -> Result<(), String> {
        match self {
            Sink::Ws(ws) => {
                ws.send(Message::binary(pcm))
                    .map_err(|e| format!("audio socket: {e}"))?;
                // Notice a server-side close (e.g. 1008 when no live run is active).
                match ws.read() {
                    Ok(Message::Close(frame)) => Err(match frame {
                        Some(f) => {
                            format!("backend closed the audio socket: {} {}", f.code, f.reason)
                        }
                        None => "backend closed the audio socket".into(),
                    }),
                    Ok(_) => Ok(()),
                    Err(tungstenite::Error::Io(e))
                        if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) =>
                    {
                        Ok(())
                    }
                    Err(e) => Err(format!("audio socket: {e}")),
                }
            }
            Sink::Wav(f, bytes) => {
                *bytes += pcm.len() as u32;
                f.write_all(&pcm).map_err(|e| e.to_string())
            }
        }
    }

    /// Close cleanly: WebSocket close handshake (bounded wait), or patch the WAV sizes.
    pub fn close(self) {
        match self {
            Sink::Ws(mut ws) => {
                let _ = ws.close(None);
                let deadline = Instant::now() + Duration::from_millis(500);
                while Instant::now() < deadline {
                    match ws.read() {
                        Err(tungstenite::Error::Io(e))
                            if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) => {}
                        Err(_) => break, // ConnectionClosed: handshake done
                        Ok(_) => {}
                    }
                }
            }
            Sink::Wav(mut f, bytes) => {
                let _ = f.seek(SeekFrom::Start(0));
                let _ = f.write_all(&wav_header(bytes));
            }
        }
    }
}

/// 44-byte PCM WAV header for 16 kHz mono 16-bit.
fn wav_header(data_bytes: u32) -> [u8; 44] {
    let mut h = [0u8; 44];
    let mut put = |at: usize, b: &[u8]| h[at..at + b.len()].copy_from_slice(b);
    put(0, b"RIFF");
    put(4, &(36 + data_bytes).to_le_bytes());
    put(8, b"WAVEfmt ");
    put(16, &16u32.to_le_bytes());
    put(20, &1u16.to_le_bytes()); // PCM
    put(22, &1u16.to_le_bytes()); // mono
    put(24, &SAMPLE_RATE.to_le_bytes());
    put(28, &(SAMPLE_RATE * 2).to_le_bytes());
    put(32, &2u16.to_le_bytes());
    put(34, &16u16.to_le_bytes());
    put(36, b"data");
    put(40, &data_bytes.to_le_bytes());
    h
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wav_file_has_correct_sizes() {
        let path = std::env::temp_dir().join(format!("wingline-sink-{}.wav", std::process::id()));
        let mut s = Sink::wav(&path).unwrap();
        s.send(vec![0; 1600]).unwrap();
        s.close();
        let b = std::fs::read(&path).unwrap();
        std::fs::remove_file(&path).ok();
        assert_eq!(b.len(), 44 + 1600);
        assert_eq!(&b[0..4], b"RIFF");
        assert_eq!(u32::from_le_bytes(b[4..8].try_into().unwrap()), 36 + 1600);
        assert_eq!(u32::from_le_bytes(b[24..28].try_into().unwrap()), 16_000);
        assert_eq!(u32::from_le_bytes(b[40..44].try_into().unwrap()), 1600);
    }

    #[test]
    #[allow(clippy::result_large_err)] // tungstenite's callback signature
    fn websocket_sends_binary_frames_without_origin_then_closes() {
        use tungstenite::handshake::server::{Request, Response};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (tcp, _) = listener.accept().unwrap();
            let mut seen = (String::new(), true);
            let mut ws = tungstenite::accept_hdr(tcp, |req: &Request, resp: Response| {
                seen = (req.uri().to_string(), req.headers().contains_key("origin"));
                Ok(resp)
            })
            .unwrap();
            let mut frames = Vec::new();
            loop {
                match ws.read() {
                    Ok(Message::Binary(b)) => frames.push(b.len()),
                    Ok(Message::Close(_)) | Err(_) => break,
                    Ok(_) => {}
                }
            }
            let _ = ws.flush(); // complete the close handshake
            (seen, frames)
        });
        let mut s = Sink::connect(port, "them").unwrap();
        s.send(vec![0; 1600]).unwrap();
        s.send(vec![0; 1600]).unwrap();
        s.close();
        let ((uri, has_origin), frames) = server.join().unwrap();
        assert_eq!(uri, "/audio?speaker=them");
        assert!(!has_origin);
        assert_eq!(frames, vec![1600, 1600]);
    }

    #[test]
    fn websocket_reports_server_close() {
        use tungstenite::protocol::{frame::coding::CloseCode, CloseFrame};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (tcp, _) = listener.accept().unwrap();
            let mut ws = tungstenite::accept(tcp).unwrap();
            ws.close(Some(CloseFrame {
                code: CloseCode::Policy,
                reason: "no live run".into(),
            }))
            .unwrap();
            while ws.read().is_ok() {}
        });
        let mut s = Sink::connect(port, "me").unwrap();
        let mut err = None;
        for _ in 0..200 {
            if let Err(e) = s.send(vec![0; 1600]) {
                err = Some(e);
                break;
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        s.close(); // sends our close reply so the server thread can finish
        server.join().unwrap();
        let err = err.expect("server close not noticed");
        assert!(err.contains("1008") && err.contains("no live run"), "{err}");
    }
}
