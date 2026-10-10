# Decisions

Deviations from SPEC.md and spike results. One entry per decision, newest last.
Status: **Proposed** (awaiting Michael), **Accepted**, or **Rejected**.
D1–D11 accepted by Michael on 2026-10-09.

Context: [docs/intent/wingline-v1.md](intent/wingline-v1.md). Michael confirmed that the SPEC.md stack is a default to simplify, while PRD/TEST_PLAN behavior is binding.

## D1. SQLite + sqlite-vec + FTS5 instead of Postgres + pgvector in Docker. Accepted
- Was: Postgres with pgvector and Postgres full-text search, run via docker-compose (SPEC §2, §11).
- Now: one SQLite file per index. sqlite-vec for vectors, built-in FTS5 (BM25) for keywords, merged with RRF as specced.
- Why: no Docker install on a new employer's laptop, no server process, the index is one file you can copy. For one user and a corpus of tens of thousands of chunks, sqlite-vec's brute-force KNN takes milliseconds.
- Risk: sqlite-vec is pre-1.0. The retrieval spike (S1) measures latency, and SQL stays behind one small store module so a swap stays cheap.

## D2. Drop docker-compose; the backend runs as a local Python process. Accepted
- Was: docker-compose with postgres + backend.
- Now: `uv run` starts the FastAPI backend, bound to 127.0.0.1. Packaging it as a Tauri sidecar is an M5 concern.
- Why: follows from D1. Nothing left needs a container.

## D3. Pydantic models are the schema source; no codegen pipeline. Accepted
- Was: JSON Schema in packages/schema, generated into TypeScript and Python types.
- Now: the four contract types (TranscriptEvent, Detection, Answer, Citation) are Pydantic models in the backend. A script exports their JSON Schema to `schema/*.json` (a snapshot for the drift test; fixtures are validated by the Pydantic models directly). TypeScript types are hand-written in one file, and a CI test fails if the exported schema changes without the TS file and snapshot being updated.
- Why: four small types don't justify a codegen toolchain spanning two languages.

## D4. Root package.json scripts as the task runner instead of make. Accepted
- Was: `make` targets.
- Now: `npm run dev | test | eval | eval-smoke`, each calling `uv run ...` or `cargo`/`tauri` as needed.
- Why: make isn't on Windows by default. Node is already required for the Tauri UI, so this adds no tool. CLAUDE.md allows "an equivalent cross-platform task runner".

## D5. Embeddings: local by default, cloud as the comparison. Accepted (S1 decides)
- Was: "cloud API first, local model later" (SPEC §2).
- Now: S1 measures a local ONNX model (via fastembed, e.g. a bge/jina code-capable model) on the 20 spike questions. Only if it misses 70% top-8 after chunking fixes does S1 add Voyage `voyage-code-3` for comparison. Local wins ties.
- Why: cloud embedding sends the **entire** indexed codebase to a third party, which breaks the egress statement in SPEC §10 ("question plus retrieved snippets" only). Local embedding also needs no extra API key and makes re-indexing a new company's repos free. Query embedding is one short string, so the latency impact is small.

## D6. Audio goes from the Rust core to the Python backend; STT adapters live in Python. Accepted
- Was: unspecified where the STT adapter runs.
- Now: Rust (Tauri) only captures the two labeled PCM streams (me/them) and forwards them over the local WebSocket. All provider adapters (STT, LLM, Embedding) and all TranscriptSources (Live, Replay) live in the Python backend.
- Why: one language for every swappable provider, so a local Whisper later is a Python drop-in. The eval harness and ReplaySource run with no desktop app. A localhost hop costs well under the latency slack.

## D7. LLM adapter speaks Anthropic and OpenAI-compatible APIs. Accepted
- Now: two LLM adapters. Anthropic (v1 default: Haiku tier for detection, Sonnet tier for answers, both configurable) and a generic OpenAI-compatible chat endpoint (base URL + model in config) that covers Ollama, LM Studio, and vLLM.
- Why: Michael wants "local LLM is a config change". This is the cheapest way to get there without building local providers.

## D8. Plain HTTP on 127.0.0.1 for control. Accepted
- Was: "WebSocket for events, HTTPS for control".
- Now: WebSocket for events and plain HTTP for control, both bound to 127.0.0.1. TLS and auth only if binding elsewhere is ever added (SPEC §10 already requires auth for that).
- Why: TLS on loopback adds certificate handling without any security gain.

## D9. Index refresh: on demand plus a documented git hook. Accepted
- Was: F4 "on demand and on a schedule or commit hook".
- Now: a `wingline index` CLI and a "Re-index" button. The docs include a `post-merge` git hook and a cron/Task Scheduler one-liner that call the CLI. No built-in scheduler.
- Why: meets F4 with no daemon code.

## D10. Reranker built only if the eval needs it. Accepted
- Was: optional rerank behind a flag.
- Now: the `--no-rerank` flag exists from M1, but no reranker is implemented until an M2 eval shows retrieval misses that ranking would fix.
- Why: YAGNI. The flag keeps the eval interface stable.

## D11. Name stays Wingline. Accepted
- On 2026-10-09 the project was briefly renamed Trolla, then reverted the same day (Michael's call). The repo is github.com/michaelvp411/wingline (private). The name lives in package names and the app title only, so a later rename stays cheap. Trademark clearance is still open (CLAUDE.md checkpoint 4).

## D12. License identifier AGPL-3.0-or-later. Proposed
- CLAUDE.md says "AGPL-3.0" without choosing "-only" or "-or-later". Using `AGPL-3.0-or-later`, the form the GNU license notice recommends. Michael: switch to `-only` if you'd rather not allow future AGPL versions. It is a one-line sed across headers today.

## D13. Parallel task execution. Accepted
- Michael, 2026-10-09: "one milestone at a time" became "tasks run in parallel when dependencies allow; gates still pass in order", to allow multi-agent building. Desktop builds are verified in CI rather than locally until Rust is installed on a dev machine.

## D15. Seed corpus tooling: Python fetch script and TOML sources config. Proposed
- Was: `seed/fetch_seed.sh` and `seed/sources.yaml` (TEST_PLAN §1).
- Now: `seed/fetch_seed.py` (stdlib, run with `npm run seed`) and `seed/sources.toml` (read with stdlib `tomllib`). `SEED_LOCK` is TOML too.
- Why: bash isn't on stock Windows, and TOML needs no PyYAML dependency.

## D16. Ingestion: chunk cap, doc anchors, JSONL hand-off, tree-sitter pin. Proposed
- Chunks are whole-line ranges capped at 1,500 chars (~400-500 tokens: fits a 512-token local embedding model, D5, and keeps 8 chunks near 4k prompt tokens). Small neighboring declarations or paragraphs are packed into one chunk; oversized ones become windows with a 3-line overlap. A single line over the cap stays whole (seed corpus max: 5,784 chars, a generated schemas.md table row).
- `doc://` URIs use the GitHub-style anchor of the innermost heading, with GitHub's `-1`, `-2` suffixes for repeated headings (the API reference repeats "Code samples" per endpoint). Pieces of one split section share a URI; `chunk_id` tells them apart.
- Until #10 lands the SQLite store, `wingline index` writes chunks to a JSONL file (`--out`, default `data/chunks.jsonl`, gitignored). That file is the hand-off.
- Secret scan skips the whole file (SPEC §10). At the pinned seed it skips one file, `site/src/api/api.ts`, for a hardcoded dev CSRF token: the scanner is right about the shape, but the file is the frontend API client. Michael: keep it out, or add a per-source allowlist.
- `tree-sitter` is pinned `<0.26`: 0.26.0 segfaulted walking the tree of real corpus files (e.g. `coderd/ai_providers.go`) on Linux x86_64 with Python 3.12; 0.25.2 parses all 2,589 files.
- Why: the SPEC fixes neither a chunk size nor a doc anchor format, and storage is #10's job.

## Unchanged from SPEC
Tauri v2 (Rust capture + React/TS UI), Python 3.12 + FastAPI, tree-sitter chunking with sliding-window fallback, the hybrid retrieval design, the answer policy and verifier (SPEC §6), the latency budget, the data contracts' fields, the spikes in §12, and the STT choice between Deepgram and AssemblyAI made at spike S2.
