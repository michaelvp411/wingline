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

## D18. S4 LLM latency: Haiku 5.5 for both roles; answers stream as tagged lines. Proposed
- Spike (SPEC §12.4, #12): `eval/spikes/s4_llm_latency.py`, run 2026-10-10 from WSL2 on Michael's PC against the Anthropic API, sequential calls, configs interleaved per round. Answer prompt: SPEC §6 rules plus the 8 chunks `search()` returns for one of 4 rotated S1 questions (s1-01, -05, -10, -17), about 3,350 input tokens (2,400 on Opus's tokenizer), `max_tokens` 600, output a headline, evidence rating, up to 3 bullets, up to 3 cites. "off" = thinking disabled (Haiku `disabled`, Sonnet `between_tools`); "low" = adaptive thinking at effort low. Seconds:

  | Config | n | TTFT p50 | TTFT p95 | Headline line done p50 / p95 | Total p50 | Total p95 | Output tokens p50 (max) |
  |---|---|---|---|---|---|---|---|
  | Haiku 5.5, off | 24 | 0.61 | 0.68 | 0.83 / 0.96 | 1.82 | 2.11 | 298 (381) |
  | Haiku 5.5, low | 24 | 0.62 | 2.12 | 0.79 / 2.36 | 1.70 | 2.99 | 306 (600, 2 runs hit the cap while thinking) |
  | Sonnet 5.5, off | 24 | 0.88 | 1.42 | 1.18 / 1.80 | 3.04 | 3.48 | 363 (414) |
  | Sonnet 5.5, low | 24 | 0.95 | 1.19 | 1.30 / 1.81 | 3.01 | 3.88 | 338 (415) |
  | Opus 5.5, low (reference) | 10 | 1.42 | 5.23 | 1.88 / 5.53 | 4.12 | 8.27 | 336 (382) |
  | Detection, Haiku 5.5, off | 24 | 0.57 | 0.69 | n/a | 0.91 | 1.03 | 35 (36) |
  | Detection, Haiku 5.5, low | 24 | 0.40 | 0.45 | n/a | 0.64 | 0.71 | 35 (36) |

  Detection call: a 6-utterance transcript window, about 250 input tokens, reply `KIND:` + `QUESTION:` (35 output tokens, not the ~100 first assumed; the two-line reply is all stage 2 needs). Every answer run started with HEADLINE and carried EVIDENCE and 1-3 CITE lines.
- Budgets (SPEC §7): LLM first token 1.2 s, generation 1.5 s (2.7 s to complete), detection 0.4 s.
- **Answer default: `claude-haiku-5-5`, thinking off.** The only tier inside both LLM budgets at p95 (TTFT 0.68, total 2.11). Sonnet 5.5 misses both at p95 (TTFT 1.42, total 3.48); Opus is out. This reverses D7's "Sonnet tier for answers" default on latency alone. Answer quality isn't measured yet: if the M2 eval shows Haiku below the 85% accuracy gate and Sonnet above it, switch with `WINGLINE_LLM_ANSWER_MODEL=claude-sonnet-5-5`. Measured retrieval (p95 63 ms, D17) leaves about 0.7 s of its 0.8 s budget unused, which roughly covers Sonnet's overshoot end to end.
- **Detection default: `claude-haiku-5-5`, adaptive thinking at effort low**, which measured faster than thinking disabled on this prompt (p50 0.64 vs 0.91). It still misses the 0.4 s budget (p50 0.64, p95 0.71); a round trip to the API from here is most of that. The end-to-end budget still holds with measured numbers: first visible text p50 = 0.6 STT + 0.64 detect + 0.05 retrieval + 0.83 headline = 2.1 s (target 3.0); answer complete p95 = 0.6 + 0.71 + 0.06 + 2.11 = 3.5 s (target 5.0). If detection becomes the bottleneck: start retrieval on the stage-1 gate in parallel with stage 2, as SPEC §7 suggests.
- **Structured output while streaming: tagged lines, not JSON** (`providers/llm_format.py`). The model writes `HEADLINE:`, `EVIDENCE:`, `BULLET:` (0-3), `CITE: <chunk_id> | <quote>` (1-3), optional `FOLLOWUP:`, one per line, headline first; `fields()` yields each field the moment its line ends, so the console can show the headline after about 0.8 s. Why not the API's structured outputs: they're Anthropic-only (the OpenAI-compatible adapter must work with small local models), and streaming partial JSON needs an incremental parser to get the headline early. Quotes stay verbatim with no JSON escaping, which is what the verifier compares. A malformed line is dropped, and a missing citation already forces abstention. The `LLM` protocol stays `stream(system, prompt, max_tokens) -> text`.
- Thinking on answers is off where the model allows: Haiku at effort low sometimes thinks first, which tripled TTFT p95 (2.12 vs 0.68) and twice hit the token cap.

## D19. Answer service: verifier rule, point-based confidence, abstain rules. Proposed
- Numbering: D19 was the next free number on `m1/llm`; parallel branches may also claim D19, so renumber on merge.
- **Verifier** (`services/backend/src/wingline/answer.py`, SPEC §6.3): a citation is kept only if its chunk id is in the 8 retrieved chunks and its quote is a substring of that chunk's text after the same normalization on both sides: (1) line-leading markup removed (`>`, `//`, `#`, `*`), (2) whitespace runs collapsed to one space and ends stripped, (3) one pair of quote marks or backticks wrapping the whole quote removed. Case, punctuation and Unicode compare exactly. Why (1): in a live run the model quoted a sentence that crosses a `> ` blockquote line break and was rejected; removing a line-start marker can only join adjacent lines, never invent words. **Stricter than SPEC:** a citation with no quote fails (SPEC only checks quotes that are present). A chunk cited twice counts once.
- **Confidence points (0-4):** EVIDENCE strong = 2, partial = 1; +1 if the best verified cited chunk's RRF score is at least `WINGLINE_CONF_MIN_SCORE` (default 0.025: it ranked high in both the vector and keyword lists; a chunk found by one list alone scores at most 1/61 = 0.0164); +1 if the verifier dropped no cited chunk. High at 4 or more points (`WINGLINE_CONF_HIGH`), medium at 3 (`WINGLINE_CONF_MEDIUM`), otherwise low.
- **Abstain** when any of these holds: no citation survives the verifier, EVIDENCE is weak, none or missing, the headline is missing, the LLM call fails, or points are below `WINGLINE_CONF_ABSTAIN_BELOW` (default 2). An abstention has headline "Not enough evidence. Verify with engineering", no bullets, confidence low, and the top 3 retrieved chunks as citations with no quotes. The follow-up question is kept.
- **Conflicts** (SPEC §6.5): a new optional `CONFLICT:` tagged line. The service puts "Sources conflict: ..." in the first bullet and caps confidence at medium, or low when fewer than 2 citations verify. Proposed contract change (not made): `Answer.conflict: str | None`, so the console stops parsing text for it.
- **Streaming:** a partial Answer (unverified headline and bullets, no citations, placeholder confidence low) is sent once both HEADLINE and EVIDENCE have arrived and EVIDENCE is strong or partial, then once per new bullet. So a weak/none answer never flashes a headline, but a headline whose citations then fail verification is replaced by the abstention in the final Answer. This is the tradeoff between SPEC §6.6 (headline as soon as it's complete) and §6.3 (verify before display).
- **Timings:** `detect_ms` comes from the caller; `total_ms` = detect_ms + the service's measured wall time (retrieval, LLM, verification).
- Why: simple, explainable rules with every threshold in env vars, to be tuned on the M2 eval. None of the defaults is measured against fixtures yet.

## D20. Question detector: regex gate, Haiku rewrite with thinking off, 1.2 s silence rule. Proposed
- `wingline/detect.py` (#14). `Detector.detect(event) -> list[Detection]`, the `pipeline.Detector` protocol from #16 (checked by a replay of `sample-00-demo` on the m1/pipeline branch), plus `tick(now)` and `flush()` for the silence rule. Wiring it in is one line in `pipeline.default_detector()` once both branches land. The pipeline has no end-of-call hook, so a call that ends on a held unfinished turn drops it until it calls `flush()`. One module, not the `detect/` package the issue named: it is about 150 lines.
- Stage 1: a regex over final "them" utterances (any `?`, auxiliary + pronoun like "does it", "how do", "what happens", "is there a", "whether", "wants to know", pricing/licence/trial words). Recall-first: stage 2 is the precision filter. "me" lines and partials never trigger; "me" lines are context.
- Silence rule: a "them" turn that ends without `.?!`, ends in `...`, or ends on a dangling word ("and", "the", "with") is held. A "them" final within 1.2 s of stream time joins it (all its ids go into `trigger_event_ids`); once 1.2 s passes (seen from the next event's `t_start`, `tick(now)`, or `flush()` at end of call) stage 2 runs on it and `detected_at` is the held turn's `t_end + 1.2`. Event timestamps only, no wall clock, so fast replay matches live.
- Stage 2: the last 6 final utterances, both speakers, labeled `me:`/`them:`; a ~190-token system prompt defining the three kinds; reply `KIND:` / `QUESTION:` (standalone, pronouns resolved), `max_tokens` 80. `other` or an unparseable reply yields nothing.
- **Detect role now runs Haiku 5.5 with thinking disabled, not effort low** (changes D18). A/B on 2026-10-10, WSL2, same 3-line window, 15 interleaved calls each: this prompt at effort low p50 0.83-0.85 s / p95 1.16-1.62 s; thinking off p50 0.61-0.62 s / p95 0.64-0.68 s; S4's original prompt at effort low p50 0.60 s. The longer prompt makes effort low think first. Both roles now share `_NO_THINKING`.
- Dev set (`eval/detect_dev/dev_set.json`, 36 hand-written items: 20 technical incl. pronoun follow-ups, embedded and unfinished questions, 4 buying signals, 6 social/rhetorical, 6 statements; **not** the eval fixtures, #18 owns the official numbers). Live run, 2 rounds, 62 stage-2 calls: **stage-2 latency p50 0.84 s, p95 0.95 s** (repeat runs: 31 calls p50 0.86 / p95 0.98; 62 calls p50 0.82 / p95 0.94); **precision 1.00 (48/48), recall 1.00 (48/48)**; kind right on 46/48 (a rollout-timeline question went to technical_question instead of buying_signal). The first run, before "whether"/"wants to know" joined the gate, missed 2 embedded questions at stage 1 (recall 0.917).
- Latency: stage 2 misses the 0.4 s budget (p50 ~0.85 s on varied prompts; ~0.62 s when the same prompt repeats). TTFT alone is ~0.4 s from here, so no prompt trim reaches 0.4 s on a cloud round trip. The end-to-end targets still hold on measured numbers: first text p50 = 0.6 STT + 0.86 detect + 0.05 retrieval + 0.83 headline = 2.3 s (target 3.0); complete p95 = 0.6 + 0.98 + 0.06 + 2.11 = 3.8 s (target 5.0). Proposal: re-budget detection to 1.0 s out of retrieval's unused ~0.75 s instead of building around it. If M2 still needs time back: (a) skip stage 2 for a stage-1 hit with no pronoun and no social pattern and use the raw text as the question (saves the whole call, costs precision, measure in the eval); (b) the pipeline can call `detect.gate(text)` and start retrieval on the raw turn while stage 2 runs, though retrieval is only ~50 ms so the gain is small.

## D21. Pipeline and API (#16): stubs behind narrow protocols, origin check, no re-index endpoint yet. Proposed
- Detector and answerer plug in through two protocols in `wingline/pipeline.py`; a stub of each runs the loop until #14 and #15 land. Answers stream as `(Answer, final)` pairs; the pipeline passes the measured `detect_ms` to `answer()`, matching the answer service in #37.
- The API stays in `app.py` (one small file) instead of the issue's `api/*.py`. Requests carrying an `Origin` outside the desktop allowlist get 403 on HTTP and close 1008 on `/ws`, because CORS alone still lets a web page fire a simple POST at localhost. No `Origin` (scripts, the eval) is allowed: such a client could call the HTTP API anyway.
- Fixtures record one time per event, so replay sets `t_start = t_end = t`. A partial and the same speaker's next final share the id `<fixture>:<index of the first one>`. Fixture files are validated strictly (unknown fields fail), `reviewed` is per question, and labels may name only final "them" events.
- The issue's "re-index" HTTP endpoint is deferred: a full index takes about 24 min (D17) and `wingline index` covers it. Add the endpoint with the console's Re-index button.

## D25. Live transcription (#21, S2): OpenAI Realtime, client-side VAD, gpt-live-transcribe. Proposed
- **Provider: OpenAI** (Michael's call on 2026-10-11, replacing the SPEC's Deepgram/AssemblyAI choice; no adapter for those was built). `WINGLINE_STT=openai` (`providers/stt_openai.py`), key `OPENAI_API_KEY`, model `WINGLINE_STT_MODEL` (default `gpt-live-transcribe`). `WINGLINE_STT=stub` (the default) transcribes nothing. Plain `websockets`, no vendor SDK.
- **Protocol** (Realtime API GA, read 2026-10-11 from https://developers.openai.com/api/docs/guides/realtime-transcription, https://developers.openai.com/api/docs/guides/realtime-vad, https://developers.openai.com/api/reference/resources/realtime/client-events and .../server-events, https://developers.openai.com/api/docs/models/gpt-live-transcribe): one WebSocket per capture stream to `wss://api.openai.com/v1/realtime?intent=transcription`, header `Authorization: Bearer <key>`, no `OpenAI-Beta` header. The docs don't print this URL for transcription; it was confirmed against the API (it answers `session.created` with a `realtime.transcription_session`; `/v1/realtime/transcription_sessions` refuses a WebSocket with 403). First message `session.update` with `session.type: "transcription"`, `audio.input.format: {type: "audio/pcm", rate: 24000}` (the only rate), `audio.input.turn_detection: null`, `audio.input.transcription: {model, languages: ["en"]}` for gpt-live-transcribe (`language: "en"` for the others) plus `delay` for gpt-live-transcribe and gpt-realtime-whisper (`WINGLINE_STT_DELAY`, default `low`). Client events: `input_audio_buffer.append` (base64 PCM), `input_audio_buffer.commit`, `input_audio_buffer.clear`. Server events used: `input_audio_buffer.committed` (item_id), `conversation.item.input_audio_transcription.delta` (item_id, delta), `...completed` (item_id, transcript), `...failed`, `error`. A session expires after 60 min (`expires_at`; ponytail note in the adapter).
- **Turns: client-side energy VAD, every model.** gpt-live-transcribe and gpt-realtime-whisper refuse `server_vad`/`semantic_vad` and the docs say to commit each turn from a client VAD, so all models share that path: a 20-100 ms frame with RMS above 300 (about -41 dBFS, `providers.VOICE_RMS`) is speech; `WINGLINE_STT_SILENCE_MS` (default 300) of quiet after speech commits the turn; a turn under 100 ms of speech is cleared instead (the API refuses commits under 100 ms); a 15 s turn is committed anyway (a mic that never reads quiet still yields finals). Silence between turns isn't sent, except a 0.3 s pre-roll before each onset, so only speech leaves the machine. The live models stream deltas while the person talks; gpt-transcribe and gpt-4o-*-transcribe send theirs after the commit.
- **Ids and times.** Every event of a turn has the id `live:<speaker>:<item_id>`, so a final replaces its partials exactly as in replay (the live UI relies on it). The API returns no timestamps, so t_start/t_end are the VAD's voice onset and last voiced frame on the call clock; against the TTS manifests they matched the true line ends (median error 0.000 s, max 0.010 s, gpt-live-transcribe run). Audio arrives at 16 kHz (the capture contract) and is resampled to 24 kHz in the adapter by linear interpolation.
- **Clock rules** (`sources/live.py`). t = seconds since `POST /live`. A stream's clock starts at the wall time its `/audio` socket connected and then advances by sample count. If capture stalls for over 1 s (the wall clock gets ahead of the sample clock), the clock jumps to the wall clock so later times don't drift. `Timings.stt_final_ms` = how far the stream clock had run past the final's t_end when the final arrived (end of speech to final received); the pipeline copies the value for a question's last trigger utterance into its answers. With capture at 1x this equals the S2 measure below.
- **Tick on silence** (closes the D20 ponytail). Once a "them" final has arrived and the "them" stream has had neither a voiced frame nor a newer transcript for 1.2 s on its clock, the source puts that stream time on the pipeline's detection queue (`set_tick`), and the pipeline calls `Detector.tick(now)`, so a held unfinished question fires 1.2 s after its last word instead of waiting for the next utterance. If frames stop (socket closed or capture paused), a 0.25 s ticker extends the stream clock by wall time for this check. Replay is unchanged (it never calls `set_tick`).
- **API.** `POST /live` (409 while a replay or live run is active, 503 if `WINGLINE_STT` or its key is missing) and `/audio?speaker=me|them` exactly per the contract; close 1008 for "no live run", a bad speaker, a second socket for a speaker already streaming, or a browser Origin; the backend closes `/audio` sockets with 1000 when the run ends. `POST /stop` cancels the run; every STT stream then commits its open turn and gets 3 s to deliver outstanding finals before its socket closes. An STT failure ends the run with an error message (ponytail note in `sources/live.py`).
- **S2** (`eval/spikes/s2_stt.py`, run 2026-10-11 from WSL2 on Michael's PC). Audio: `scripts/make_audio_fixtures.py` spoke every final fixture line with OpenAI `gpt-4o-mini-tts` (voices coral for "them", ash for "me"), 16 kHz, silence trimmed. The harness streams the 102 "them" lines of the five call fixtures at 1x, 1.5 s apart (14.2 min of audio per config), all configs in parallel on the same audio. Finalization latency per line = audio released when the first final reaching the line's end arrived, minus the line's true end (from the TTS manifest): the VAD silence wait is included. WER = word edit distance of all finals against the fixture text, lowercased, punctuation dropped (1,919 reference words). Seconds:

  | Config (model:silence ms:delay) | lines | missed | final p50 | final p95 | max | WER | finals | cost, at most |
  |---|---|---|---|---|---|---|---|---|
  | gpt-live-transcribe (300, low) | 102 | 0 | 0.86 | 0.96 | 1.11 | 2.9% | 358 | $0.24 |
  | gpt-live-transcribe:200:minimal | 102 | 0 | 0.73 | 0.84 | 0.90 | 6.6% | 402 | $0.24 |
  | gpt-realtime-whisper (300, low) | 102 | 0 | 0.83 | 0.95 | 5.58 | 4.8% | 358 | $0.24 |
  | gpt-transcribe (300) | 102 | 0 | 0.82 | 0.95 | 1.32 | 2.2% | 358 | $0.06 |
  | gpt-4o-mini-transcribe (300) | 102 | 0 | 0.75 | 0.97 | 1.77 | 3.0% | 358 | $0.04 |
  | *second run, same audio:* | | | | | | | | |
  | gpt-live-transcribe:200 (low) | 102 | 0 | 0.75 | 0.84 | 1.72 | 3.4% | 402 | $0.24 |
  | gpt-live-transcribe:300:minimal | 102 | 0 | 0.81 | 0.91 | 0.96 | 5.6% | 358 | $0.24 |
  | gpt-transcribe:200 | 102 | 0 | 0.67 | 0.90 | 1.21 | 2.6% | 402 | $0.06 |

  Cost column: list price per minute (pricing page, 2026-10-11) times all 14.2 minutes; silence isn't sent, so the bill is lower. The two runs together: at most $1.38 of transcription at list price. TTS: 14,602 characters, about 16.6 min of speech; gpt-4o-mini-tts bills $12 per 1M audio output tokens and the tokens per second weren't measured, so the TTS cost isn't known exactly (see the OpenAI usage page).
- **Result: every config misses the 0.6 s STT budget**, by 0.07-0.26 s at p50: about 0.3 s is the VAD silence wait and 0.45-0.55 s is the API returning the final after the commit. End to end it still fits, on measured numbers: first text p50 = 0.86 STT + 0.86 detect (D20) + 0.05 retrieval + 0.83 headline = 2.6 s (target 3.0); complete p95 = 0.96 + 0.98 + 0.06 + 2.11 = 4.1 s (target 5.0). The `wingline live` run of sample-00-demo through the whole pipeline reported stt final 820 and 860 ms on its two answered questions, total (detect to final answer) 2.9 s each.
- **Recommendation: gpt-live-transcribe, 300 ms, delay low** (default). It streams captions while the person talks, which the console shows, at 2.9% WER and the same latency as the others. gpt-transcribe is the alternative: best WER (2.2%) and a quarter of the price, but its text appears only after each turn ends (`WINGLINE_STT_MODEL=gpt-transcribe`). With 200 ms of silence it is the fastest config measured (p50 0.67 s, p95 0.90 s, WER 2.6%). gpt-realtime-whisper is worse on WER and had a 5.6 s outlier. Delay `minimal` costs WER (5.6% vs 2.9% at 300 ms) for 0.05 s, so the default stays `low`. 200 ms of silence saves about 0.1 s at p50 for +0.5 points of WER and 12% more fragments, so the default stays 300 until Level 3 shows which matters more.
- **Open:** (1) at 300 ms, TTS pauses split each line into 3.5 finals on average (358 finals for 102 lines); the detector joins unfinished pieces, but a split can still drop punctuation (sample-00-demo: "How" / "To upgrades work" / "When a new version comes out." never passed the stage-1 gate). Level 3 detection recall decides whether a longer silence is worth the latency. (2) Synthetic speech only; the docs warn against choosing settings from synthetic audio. Re-run S2 on real call audio at M3. (3) Getting under 0.6 s would need emitting the final from the live model's deltas at commit time instead of waiting for `completed`; not done.
- **Self-hosted path:** a local Whisper (faster-whisper, whisper.cpp) is a drop-in behind the same `STT` interface (`transcribe(AsyncIterator[AudioFrame]) -> AsyncIterator[TranscriptEvent]`) and can reuse the VAD and turn logic; out of scope for v1.
- **Egress:** with `WINGLINE_STT=openai`, call audio (speech only) goes to OpenAI; README updated.

## Unchanged from SPEC
Tauri v2 (Rust capture + React/TS UI), Python 3.12 + FastAPI, tree-sitter chunking with sliding-window fallback, the hybrid retrieval design, the answer policy and verifier (SPEC §6), the latency budget, the data contracts' fields, and the spikes in §12. The STT provider is OpenAI, not Deepgram or AssemblyAI (D25).
