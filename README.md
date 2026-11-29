# Wingline

[![ci](https://github.com/michaelvp411/wingline/actions/workflows/ci.yml/badge.svg)](https://github.com/michaelvp411/wingline/actions/workflows/ci.yml)

A self-hostable desktop console that listens to a sales engineer's call audio and shows cited, low-latency answers from the company's own code and docs. When the evidence is weak it says "Not enough evidence. Verify with engineering" instead of guessing.

**Status:** in development. Replay mode, the eval harness, audio capture and live transcription work on development builds. Answer quality has not passed its accuracy gate yet, and there are no packaged installers. See the [milestones](https://github.com/michaelvp411/wingline/milestones).

## Problem

Sales engineers get technical questions on live calls that they can't answer on the spot. The answer goes out in a follow-up email days later, which slows the deal and costs credibility. The knowledge exists in source code, docs and release notes, but nobody can search it fast enough mid-call.

Two things make this hard:

- **A wrong confident answer is worse than no answer.** So every answer must cite retrieved evidence, and the tool abstains when it can't.
- **It has to be fast enough to use mid-conversation.** The target is a complete answer within 5 seconds of the end of the question.

Full requirements: [PRD.md](PRD.md).

## Architecture

```mermaid
flowchart LR
    subgraph desktop [Desktop app: Tauri, Rust + React]
        cap["Audio capture<br/>mic = me, system audio = them"]
        ui["Console<br/>transcript, answer card, history"]
    end

    subgraph backend [Local backend: Python, 127.0.0.1 only]
        src["Transcript source<br/>live or replay"]
        det["Question detector<br/>regex gate, then fast LLM"]
        ret["Hybrid retrieval<br/>vectors + keywords, SQLite"]
        ans["Answer service<br/>citation verifier, abstention"]
    end

    cap -->|PCM| src
    fix[/"Fixture file"/] -->|replay| src
    src -->|TranscriptEvent| det --> ret --> ans --> ui
    src <-->|speech only| stt[(STT provider)]
    det <--> llm[(LLM provider)]
    ans <-->|question + snippets| llm
    idx[("Index<br/>repos and docs, embedded locally")] --> ret
```

- Everything after the transcript source sees the same events whether the call is live or replayed, so replay is a faithful test of the live pipeline.
- A verifier checks every citation before display: the chunk must be one that was retrieved, and any quote must appear in it verbatim. No valid citation means no answer.
- Embeddings are computed locally, so the indexed code and docs never leave the machine.

Full design, data contracts and latency budget: [SPEC.md](SPEC.md).

## How to run

You need [Node.js](https://nodejs.org) 20+ and [uv](https://docs.astral.sh/uv/getting-started/installation/). The desktop app also needs [Rust](https://rustup.rs) and the [Tauri v2 prerequisites](https://v2.tauri.app/start/prerequisites/).

```sh
npm install
npm test             # lint, typecheck and backend tests; no Rust or API key needed
npm run eval-smoke   # replay one seeded call through the pipeline with stub models
npm run dev          # backend on http://127.0.0.1:8765 plus the desktop app
```

Without a configured backend the console runs on built-in mock data and says so. Real answers need an index and an LLM key in `.env` (copy [.env.example](.env.example)).

Platform setup for macOS and Windows, live capture, replaying audio files and the full eval: [docs/setup.md](docs/setup.md).

## Decisions & tradeoffs

Every deviation from the spec and every spike result is recorded in [docs/decisions.md](docs/decisions.md). The ones I'd expect questions on:

- **SQLite instead of Postgres in Docker.** One file per index with sqlite-vec and FTS5. Nothing to run or administer, at the cost of scale beyond one machine.
- **Local embeddings.** The corpus never leaves the machine. The cost showed up in the retrieval spike: 12 of 20 hand-picked questions had the right evidence in the top 8, under the 70% bar I set. The right chunk was in the top 50 for 19 of 20, so it is a ranking problem, and the small local rerankers I tried didn't fix it inside the latency budget.
- **The fastest model tier for answers.** In the latency spike it was the only tier inside both LLM budgets at p95. If the eval shows it below the accuracy gate, a stronger model is one environment variable away, paid for in latency.
- **Tagged lines instead of JSON for streaming output.** The headline can be shown as soon as its line ends, quotes stay verbatim for the verifier, and it works with small local models.
- **No bot joins the call.** Audio is captured on the SE's machine, which avoids a meeting integration but means OS-specific capture code and permissions.
- **Cloud STT and LLM in v1.** Both sit behind provider interfaces, but until local providers exist "fully self-hosted" is not true, and the README says so below.
- **Replay first, live second.** Seeded fixtures with answerable, unanswerable, false-premise and conflicting-source questions make quality measurable without a live call. See [TEST_PLAN.md](TEST_PLAN.md).

## How I'd explain this to a customer

> Your SEs already know where the answer lives. They can't get to it in the eight seconds before the conversation moves on, so it becomes a follow-up email. Wingline listens to the call on the SE's own machine, spots the technical question, searches your code and docs, and puts a short answer with its source on a second screen while the customer is still talking.
>
> The part that matters is what it does when it isn't sure. It doesn't guess. Every answer points to a file and line or a doc section, the citation is checked before you see it, and if the evidence is thin it tells the SE to verify with engineering.

Questions I'd expect, and the straight answers:

- **"Where does our data go?"** See the next section. Your indexed code and docs stay local; speech and question snippets go to the providers you configure.
- **"Does a bot join our calls?"** No. Nothing joins the meeting and nothing is recorded to disk by default.
- **"How do you know it's right?"** A seeded test set with a pass bar, including questions it is supposed to refuse. It has not cleared that bar yet, and I'd say that on the call.
- **"What if our docs contradict our code?"** It is designed to say so and cite both.

## Data egress (v1)

Call audio goes to the speech-to-text provider (OpenAI's Realtime API with `WINGLINE_STT=openai`; only speech is sent, not the silence between turns), and each detected question plus its retrieved snippets goes to the LLM provider. Embeddings are computed locally, so your indexed code and docs never leave the machine. Nothing else leaves. No telemetry. The backend listens on 127.0.0.1 only.

Recording-consent laws vary by place, and Wingline captures other people's audio. A "capturing" indicator is always shown while audio is captured. This is not legal advice.

## License

[AGPL-3.0-or-later](LICENSE). Source files carry `SPDX-License-Identifier: AGPL-3.0-or-later`.
