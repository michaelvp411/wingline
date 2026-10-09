# Wingline: Architecture Spec (v0)

Read PRD.md first. This document decides the how. Where it says "spike", validate early and record the result in docs/decisions.md before building on it.
Updated 2026-10-09 for accepted decisions D1–D11 (docs/decisions.md).

## 1. Shape of the system

```
[Mic + system audio]            (apps/desktop, Rust capture core)
        |
        v
[TranscriptSource adapter] ---> TranscriptEvent stream (provider-neutral)
   - LiveCaptureSource  (v1: audio -> STT adapter)
   - ReplaySource       (v1: fixture file -> same events, timed)
   - later: VexaBotSource, ZoomRtmsSource
        |
        v
[Question detector] --> Detection {utterance window, type}
        |
        v
[Backend, local Python process on 127.0.0.1]
   Retrieval (hybrid: vector + keyword + optional rerank)
        |
        v
   Answer service (LLM provider adapter, citation verification, abstention)
        |
        v
[Console UI] answer card + transcript + history
```

Everything after the TranscriptSource only ever sees TranscriptEvents. That is what makes replay mode a faithful test of the live pipeline.

## 2. Tech choices (defaults; change with a note in docs/decisions.md)

- Desktop app: Tauri v2. Rust core for audio capture only (forwards labeled PCM streams to the backend), React + TypeScript for the console UI.
- Backend: Python 3.12 (uv), FastAPI, async, run as a local process (no Docker). Ingestion, retrieval, answer service, eval harness, every provider adapter (STT, LLM, Embedding) and every TranscriptSource.
- Storage: one SQLite file per index: sqlite-vec for embeddings, FTS5 (BM25) for keyword. No database server.
- Chunking: code by symbol or file region (tree-sitter where a grammar exists, fallback to sliding windows with overlap). Docs by heading section.
- Embeddings and LLM: behind provider interfaces. v1 default LLM is the Anthropic API; a second adapter speaks any OpenAI-compatible endpoint (Ollama, LM Studio, vLLM) so a local LLM is a config change. Embeddings default to a local model (no corpus egress); the retrieval spike tries a cloud model only if the local one misses the 70% top-8 bar.
- STT: behind a provider interface. v1 uses one streaming cloud provider chosen at the capture spike (Deepgram or AssemblyAI streaming; pick on measured latency and word error rate).
- Shared types: Pydantic models in the backend are the source. Their exported JSON Schema in schema/ is a snapshot for the drift test (fixtures are validated by the Pydantic models directly); TypeScript types are hand-written in one file, with a CI drift test.
- Transport desktop to backend: WebSocket for events and audio, plain HTTP for control, both on 127.0.0.1.
- Task runner: root package.json scripts (`npm run dev | test | eval | eval-smoke`), which work on Mac and Windows.

## 3. Data contracts

```
TranscriptEvent {
  id: string            // stable per utterance revision chain
  t_start: number       // seconds from call start
  t_end: number
  speaker: "me" | "them" | string   // v1 uses "me" and "them"
  text: string
  is_final: boolean     // partials replaced by finals
  source: "live" | "replay"
}

Detection {
  id: string
  trigger_event_ids: string[]   // final utterances that formed the question
  kind: "technical_question" | "buying_signal" | "other"
  question_text: string         // cleaned, standalone form of the question
  detected_at: number
}

Answer {
  detection_id: string
  status: "answered" | "abstained"
  headline: string              // max 2 lines
  bullets: string[]             // max 3
  citations: Citation[]         // >= 1 when status == "answered"
  confidence: "high" | "medium" | "low"
  follow_up_question?: string
  timings: { stt_final_ms?, detect_ms, retrieve_ms, llm_first_token_ms, llm_total_ms, total_ms }
}

Citation {
  chunk_id: string
  uri: string        // repo://<name>@<sha>/<path>#L<a>-L<b>  or  doc://<source>/<path>#<heading>
  quote?: string     // short exact excerpt from the chunk, verified
}
```

## 4. Question detection

Stage 1, cheap gate on final "them" utterances: interrogative forms, "does it support", "can you", "how do you handle", "what happens if", and similar. Stage 2, a fast LLM call that decides whether a window of the last few utterances contains a technical question about the product and rewrites it as a standalone question (resolving "it" and "that" from context). Stage 2 runs only when stage 1 fires or after a short silence following an unfinished sentence. Target: under 0.4s added latency. Measure recall and precision against labeled utterances in the fixtures.

## 5. Retrieval

- Hybrid search: vector top-k plus keyword top-k, merged by reciprocal rank fusion. Optional rerank step behind a flag so it can be measured on or off.
- Chunks carry metadata: source, path, language, symbol name, heading path, commit sha, line range.
- The standalone question from detection is the query. Also run a rewritten keyword query that extracts identifiers (flags, config keys, env vars, API names).
- Return at most about 8 chunks to the LLM, with ids.
- Rerank: the `--no-rerank` flag exists from M1; a reranker is implemented only if M2 evals show it is needed.
- Refresh: `wingline index` CLI and a Re-index button; docs show a git post-merge hook and a cron/Task Scheduler line that call the CLI.
- Freshness: ingestion records the commit sha per source. The console shows "index as of <sha/date>". Stale-index detection is a v1 nice-to-have.

## 6. Answer policy (the core safety behavior)

1. The LLM receives the question and the retrieved chunks with ids, and must answer only from them.
2. Output is structured: headline, bullets, cited chunk ids, self-rated evidence strength.
3. A verifier runs before display: every cited chunk id must exist in the retrieved set, and any quoted excerpt must appear verbatim in its chunk. Failure removes that citation. Zero valid citations forces abstention.
4. Confidence combines retrieval scores, the LLM's evidence rating, and verifier results. Thresholds are configuration. If confidence is below the abstain threshold, show "Not enough evidence. Verify with engineering" plus the closest sources.
5. Never present an answer that conflicts with a retrieved chunk. If chunks conflict, say so and cite both.
6. Streaming: show the headline as soon as it is complete rather than waiting for the full answer.

## 7. Latency budget

Target: end of question to answer complete on screen at most 5.0s (p95). First visible text at most 3.0s (p50).

| Stage | Budget |
|---|---|
| STT finalization after speech ends | 0.6s |
| Question detection | 0.4s |
| Retrieval (embed, search, merge) | 0.8s |
| LLM time to first token | 1.2s |
| LLM generation to complete short answer | 1.5s |
| Render | 0.1s |
| Total | 4.6s (0.4s slack) |

Cumulative to first visible text is 3.0s (0.6 + 0.4 + 0.8 + 1.2). Every Answer carries per-stage timings. Replay mode cannot measure real STT latency, so the harness reports pipeline latency from the final transcript event and adds the 0.6s STT budget when comparing to the target. Live mode measures end to end.

Tactics: keep the LLM prompt small, stream output, prefetch retrieval on partial questions once a question is likely, cache embeddings of the standalone question, choose a fast model tier for detection and a stronger one for answers, and make both configurable.

## 8. Audio capture (highest-risk component, spike first)

- macOS: system audio via ScreenCaptureKit (needs screen/audio recording permission), microphone via CoreAudio. Needs a recent macOS version; record the minimum in the README.
- Windows: system audio via WASAPI loopback, microphone via WASAPI.
- Mix is not needed. Send two labeled streams (me, them) to the backend, which forwards them to STT (or one multichannel stream if the provider supports it).
- A visible "capturing" indicator is required at all times audio is being captured.
- Code signing and notarization (Mac) and signing (Windows) are needed for non-developer installs. v1 acceptance runs on Michael's own machines in development builds.
- Spike goal: prove audio from a call app and from a plain audio file reaches the STT adapter on each OS, with a stable device-selection UI.

## 9. Replay mode

`ReplaySource` reads a fixture (see TEST_PLAN) and emits TranscriptEvents with their recorded timestamps, optionally at 1x real time for demos or in fast mode for evals. It feeds the same detector, retrieval, and answer path as live. The console UI has a "Replay a call" picker so the seeded test is demoable on both OSes without audio.

## 10. Security and data egress (document this honestly in the README)

- v1 egress: audio to the STT provider, and question plus retrieved snippets to the LLM provider. Embeddings are computed locally by default, so the indexed corpus never leaves. Nothing else leaves. No telemetry.
- Secrets via environment variables or OS keychain, never committed.
- Source code ingestion is read-only. Per-source include and exclude globs. Secrets-scanning on ingest (skip files matching common secret patterns, and warn).
- The backend binds to localhost by default. Auth required before binding elsewhere.
- Transcripts are not persisted by default. Optional local persistence for eval and debugging only.
- The roadmap for a fully self-hosted mode is local STT and a local or customer-hosted LLM through the same provider interfaces.

## 11. Repo layout

```
/apps/desktop        Tauri app (src-tauri = Rust capture, src = React console)
/services/backend    FastAPI: ingest, retrieval, answer, detector, providers, API
/schema              JSON Schema exported from the backend's Pydantic models
/eval                harness, fixtures, graders, reports
/seed                scripts and lock file to fetch the seed corpus (not committed)
/docs                decisions.md, setup, architecture notes
/scripts             dev helpers, audio-fixture generation
package.json         cross-platform task scripts
LICENSE              AGPL-3.0 (official text from gnu.org)
CLAUDE.md, PRD.md, SPEC.md, TEST_PLAN.md
```

## 12. Spikes to run first (each ends with a note in docs/decisions.md)

1. Retrieval spike: index the seed corpus, run 20 hand-picked questions, record what fraction retrieve the right evidence in the top 8. If under 70%, fix chunking and ranking before building any UI.
2. STT latency spike: measure finalization latency and word error rate on synthetic audio for two streaming providers. Pick one.
3. Audio capture spike on Mac, then Windows (see section 8).
4. LLM latency spike: time to first token and full short answer for the chosen model tier with an 8-chunk prompt.
