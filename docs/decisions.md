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

## D17. Store and retrieval: arctic-embed-xs, porter FTS5, RRF k=60, 30-deep lists. Proposed
- Embedding model: `snowflake/snowflake-arctic-embed-xs` (384-d, Apache-2.0 per its model card) via fastembed on the CPU, default for `wingline index` (`WINGLINE_EMBEDDING=local`; `stub` stays for tests). Measured on the pinned corpus (27,666 chunks, WSL2, 16 threads, shared machine; per-model figures other than arctic-xs are extrapolated from a 320- or 640-chunk random sample, embedded sorted by length):

  | Model | Corpus embed | Query embed p50 |
  |---|---|---|
  | snowflake-arctic-embed-xs | 24 min measured (full `wingline index`), 20 min from sample | 2.4 ms |
  | BAAI/bge-small-en-v1.5 | 42-43 min (sample) | 3.5-3.8 ms |
  | jinaai/jina-embeddings-v2-base-code | 172 min (sample) | 20.6 ms |
  | minishlab/potion-retrieval-32M (static) | 0.4 min (sample) | 0.1 ms |

  jina-code takes hours, so it's out. arctic-xs is 2x faster than bge-small for a 1.5-point gap on the general-text MTEB retrieval table in arctic's model card (50.15 vs 51.68 nDCG@10, vendor-published, not code). potion is the fallback if indexing time becomes the complaint. None of these is measured on our questions yet: S1 does that, and swapping the model is one constant plus a re-index (the index records its model and re-embeds everything when it changes). Queries get the card's prefix ("Represent this sentence for searching relevant passages: ").
- Embedded and keyword-indexed text is `path`, then symbol or heading path, then the chunk text, because later windows of a long symbol lack its name.
- FTS5 tokenizer: `porter unicode61`. It splits identifiers at `_`, `-`, `.`, so a quoted query `"CODER_ACCESS_URL"` matches the phrase `coder access url` and finds the env var, the `--access-url` flag, and "access URL" in prose; porter folds plurals ("workspaces"). A trigram index was 102 MB vs 43 MB for this one and no faster (3.6 vs 2.3 ms median per query) and makes `"SSO"` match inside unrelated words, so it isn't used.
- Retrieval: vector top 30, BM25 top 30 over the question's non-stopwords (OR), and BM25 top 30 over identifiers pulled from the question (backticked text, `--flags`, `ENV_VARS`, `snake_case`, `dotted.keys`, `camelCase`/`CamelCase`, acronyms like `OIDC`) as exact phrases. Merged by RRF with k=60 (the constant from Cormack et al. 2009); top 8 returned. No reranker (D10).
- `PRAGMA mmap_size` is set to 1 GiB: KNN scans every vector, and without mmap each query re-read them, 1.4 s per query on a WSL `/mnt/c` path vs 13 ms with it.
- Measured: full index build 24 min 25 s wall (1,440 s embedding + inserts, 26 s ingestion), DB 128 MB (chunks 40 MB, FTS 43 MB, vectors 45 MB), unchanged re-index 29 s (4 s store sync). search() over 35 varied questions, warm: p50 47 ms, p95 63 ms on the `/mnt/c` path, p50 24 ms, p95 33 ms on ext4. Budget 0.8 s. The first search in a process takes 1.1 s (imports and model load), so the backend should load it at startup.
- `wingline index` writes the store directly; the JSONL output from D16 is gone (nothing reads it now).

## D18. Redact secret-looking strings instead of skipping files; keep enterprise/. Accepted
- Michael, 2026-10-10. Files named like secrets (.env, *.pem, key files) are still skipped whole. Elsewhere, only the credential-looking value is replaced with `[REDACTED]` (newlines kept, so line ranges and citations stay valid) and the rest of the file is indexed. Effect on the seed corpus: `site/src/api/api.ts` (Coder's frontend API client, previously skipped for a public dev CSRF token) is now indexed as 88 chunks, 1 redacted. No allow-list needed.
- `enterprise/` (Coder's source-available paid-feature code) stays in the seed corpus: it is public, read into a local index only, never run or redistributed.
- The seed corpus is only test material; scope and licensing calls for it are made without blocking (Michael's direction).

## D20. Pipeline and API (#16): stubs behind narrow protocols, origin check, no re-index endpoint yet. Proposed
- Detector and answerer plug in through two protocols in `wingline/pipeline.py`; a stub of each runs the loop until #14 and #15 land. Answers stream as `(Answer, final)` pairs; the pipeline passes the measured `detect_ms` to `answer()`, matching the answer service in #37.
- The API stays in `app.py` (one small file) instead of the issue's `api/*.py`. Requests carrying an `Origin` outside the desktop allowlist get 403 on HTTP and close 1008 on `/ws`, because CORS alone still lets a web page fire a simple POST at localhost. No `Origin` (scripts, the eval) is allowed: such a client could call the HTTP API anyway.
- Fixtures record one time per event, so replay sets `t_start = t_end = t`. A partial and the same speaker's next final share the id `<fixture>:<index of the first one>`. Fixture files are validated strictly (unknown fields fail), `reviewed` is per question, and labels may name only final "them" events.
- The issue's "re-index" HTTP endpoint is deferred: a full index takes about 24 min (D17) and `wingline index` covers it. Add the endpoint with the console's Re-index button.

## Unchanged from SPEC
Tauri v2 (Rust capture + React/TS UI), Python 3.12 + FastAPI, tree-sitter chunking with sliding-window fallback, the hybrid retrieval design, the answer policy and verifier (SPEC §6), the latency budget, the data contracts' fields, the spikes in §12, and the STT choice between Deepgram and AssemblyAI made at spike S2.
