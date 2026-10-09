# Wingline

A self-hostable desktop console that listens to a sales engineer's call audio and shows cited, low-latency answers from the company's own code and docs. When the evidence is weak it says "Not enough evidence. Verify with engineering" instead of guessing.

Status: early build (milestone M0). See [PRD.md](PRD.md), [SPEC.md](SPEC.md), [TEST_PLAN.md](TEST_PLAN.md), and the [milestones](https://github.com/michaelvp411/wingline/milestones).

## Setup

You need [Node.js](https://nodejs.org) 20+ and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs Python 3.12 for you.

macOS:

```sh
brew install node uv
npm test        # lint + backend tests
npm run dev     # backend on http://127.0.0.1:8765
```

Windows (PowerShell):

```powershell
winget install OpenJS.NodeJS.LTS astral-sh.uv
npm test
npm run dev
```

Configuration comes from environment variables; see [.env.example](.env.example). Never commit keys.

WSL note: the backend and tests run fine inside WSL, but the desktop app (Tauri) must be built and run from native Windows or macOS.

## Data egress (v1)

Call audio goes to the cloud speech-to-text provider, and each detected question plus its retrieved snippets goes to the LLM provider. Embeddings are computed locally, so your indexed code and docs never leave the machine. Nothing else leaves. No telemetry. The backend listens on 127.0.0.1 only.

Recording-consent laws vary by place, and Wingline captures other people's audio. A "capturing" indicator is always shown while audio is captured. This is not legal advice.

## License

[AGPL-3.0-or-later](LICENSE). Source files carry `SPDX-License-Identifier: AGPL-3.0-or-later`.
