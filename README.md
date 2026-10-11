# Wingline

A self-hostable desktop console that listens to a sales engineer's call audio and shows cited, low-latency answers from the company's own code and docs. When the evidence is weak it says "Not enough evidence. Verify with engineering" instead of guessing.

Status: early build (milestone M0). See [PRD.md](PRD.md), [SPEC.md](SPEC.md), [TEST_PLAN.md](TEST_PLAN.md), and the [milestones](https://github.com/michaelvp411/wingline/milestones).

## Setup

You need [Node.js](https://nodejs.org) 20+, [uv](https://docs.astral.sh/uv/getting-started/installation/) (it installs Python 3.12 for you), and, for the desktop app, [Rust](https://rustup.rs) plus the [Tauri v2 prerequisites](https://v2.tauri.app/start/prerequisites/).

macOS:

```sh
brew install node uv
xcode-select --install                                          # Xcode Command Line Tools
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh  # Rust
npm install
npm test        # lint, typecheck, backend tests (no Rust needed)
npm run dev     # backend on http://127.0.0.1:8765 plus the desktop app
```

Windows (PowerShell):

```powershell
winget install OpenJS.NodeJS.LTS astral-sh.uv Rustlang.Rustup
winget install Microsoft.VisualStudio.2022.BuildTools --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
npm install
npm test
npm run dev
```

Rust on Windows needs the MSVC toolchain (the "Desktop development with C++" build tools above). The app uses WebView2, which ships with Windows 10 (1803+) and 11; on older systems install the [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/).

`npm run backend` starts only the backend; `npm run desktop` starts only the app. The console shows a "Backend unreachable" chip until the backend answers on port 8765. Until the backend serves the console protocol (`/fixtures`, `/ws`), the console runs on built-in mock data and says "Mock data"; in a browser, `http://localhost:5173/?mock=1` (`npm run ui -w apps/desktop`) forces mock mode.

To test answers from a terminal (needs an index and `WINGLINE_LLM=anthropic` with a key in `.env`): `npm run ask -- "Does Coder support OIDC single sign-on?"` prints the headline as it streams, then bullets, verified citations, confidence, and per-stage timings.

To measure quality (TEST_PLAN §4): `npm run eval` replays every fixture in `eval/fixtures` through the real detector and answer service, grades with an LLM judge, and writes `eval/reports/<timestamp>/report.md` and `results.json` (needs the index and `WINGLINE_LLM=anthropic` with a key). `npm run eval-smoke` replays one fixture; without an LLM configured it uses stubs and needs no key. Flags: `npm run eval -- --help`.

### Live transcription without capture

`npm run live -- --wav call.wav` streams a 16 kHz mono 16-bit WAV into the backend exactly as the capture core would (`POST /live`, then binary PCM frames over `ws://127.0.0.1:8765/audio?speaker=them`, at 1x speed), and prints final transcripts, detections, answers and per-stage timings, including `stt final` (end of speech to final transcript). It uses a running backend on `WINGLINE_PORT` or starts one in-process. Options: `--speaker me|them` (default `them`), `--fast` (don't pace at 1x; only useful with the stub STT), `--wait <s>` (how long to wait for answers after the audio ends). It needs `WINGLINE_STT=openai`, `OPENAI_API_KEY`, `WINGLINE_LLM=anthropic` and an index.

`npm run audio-fixtures` speaks every fixture with OpenAI TTS into `eval/audio/<fixture>/` (gitignored): `them.wav` and `me.wav` tracks, per-line clips, and a manifest with each line's start and end. Try `npm run live -- --wav eval/audio/sample-00-demo/them.wav`. The S2 spike (`eval/spikes/s2_stt.py`) uses the same audio to measure STT latency and word error rate.

Configuration comes from a `.env` file at the repo root: copy [.env.example](.env.example) to `.env` and fill it in. Put API keys there (for example `ANTHROPIC_API_KEY`), not in global or user environment variables, so they stay scoped to this project. `.env` is gitignored; never commit it. The backend, the CLI and the eval spikes load it at startup, and a variable already set in your shell wins over the file.

WSL note: the backend and `npm test` run fine inside WSL, but the desktop app (Tauri) must be built and run from native Windows or macOS, not WSL.

## Live capture (microphone + system audio)

The desktop app captures your microphone as "me" and the computer's audio output (the call app's sound) as "them", converts both to 16 kHz mono, and streams them to the local backend, which sends them to the speech-to-text provider.

- **Windows 10/11:** mic via WASAPI, system audio via WASAPI loopback on the output device you pick. No extra permissions.
- **macOS 14.6 or later:** mic via CoreAudio, system audio via a CoreAudio process tap on the default output. macOS asks for Microphone and "System Audio Recording" permission the first time. If you said no, enable it in System Settings > Privacy & Security, then restart the app. In `npm run dev`, macOS may attribute the permission to your terminal app instead of Wingline.

Check capture without the backend or the UI (Windows or macOS):

```sh
cd apps/desktop/src-tauri
cargo run --example capture_check -- list   # list devices; * marks the default
cargo run --example capture_check           # 15 s from the default mic and default output
cargo run --example capture_check -- 30     # 30 s
```

While it runs, talk and play something (a YouTube video, say). It prints a live level meter for each stream and writes `target/capture-check/me.wav` and `target/capture-check/them.wav`, exactly the audio the backend would receive. Play them back to check. These files stay local and are gitignored.

## Data egress (v1)

Call audio goes to the speech-to-text provider (OpenAI's Realtime API with `WINGLINE_STT=openai`; only speech is sent, not the silence between turns), and each detected question plus its retrieved snippets goes to the LLM provider. Embeddings are computed locally, so your indexed code and docs never leave the machine. Nothing else leaves. No telemetry. The backend listens on 127.0.0.1 only.

Recording-consent laws vary by place, and Wingline captures other people's audio. A "capturing" indicator is always shown while audio is captured. This is not legal advice.

## License

[AGPL-3.0-or-later](LICENSE). Source files carry `SPDX-License-Identifier: AGPL-3.0-or-later`.
