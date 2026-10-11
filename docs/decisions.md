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
- Status 2026-10-10: the trigger fired at S1 (12/20 in the top 8, but 19/20 in the top 50). Local cross-encoders were built and measured in D22; none earned a place within the 0.8 s budget, so there is still no reranker and `--no-rerank` stays a no-op.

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

## D22. S1 retrieval spike: 60% top-8, under the 70% bar; no reranker ships. Proposed
- SPEC §12.1 record (issue #11). 20 questions in `eval/spikes/s1_questions.json` (drafted, not yet reviewed by Michael), index from D17 (27,754 chunks after #35, arctic-embed-xs), scorer `eval/spikes/s1_retrieval.py`, reranker sweep `eval/spikes/s1_rerank.py`.
- **Result: 12/20 = 60% hit@8, below the 70% bar. Nothing tried reaches 14/20 within the 0.8 s retrieval budget.** It is mostly a ranking problem (19/20 in the fused top 50), but the small local rerankers don't rank these conversational questions much better than RRF does.
- First-hit rank per question (`-` = not in the pool; bold rows are the candidates). Latency is rerank time per question on the CPU, measured with nothing else running (16 threads, WSL2), on top of search() at p50 47 ms / p95 63 ms.

  | Config | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 | 09 | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 | 20 | hit@8 | rerank p50 / p95 |
  |---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
  | **Baseline (D17)** | 7 | 30 | 3 | 1 | 3 | 1 | 9 | 13 | 40 | 6 | 42 | 2 | 5 | 41 | 2 | 27 | 1 | 3 | - | 1 | **12** | - |
  | List depth 50 before RRF | 8 | 32 | 3 | 1 | 3 | 1 | 12 | 19 | 41 | 8 | 43 | 2 | 5 | 41 | 2 | 29 | 1 | 3 | - | 1 | 12 | - |
  | List depth 100 | 13 | 44 | 3 | 1 | 3 | 1 | 8 | 19 | 47 | 8 | 19 | 2 | 5 | 11 | 2 | 31 | 1 | 5 | - | 1 | 12 | - |
  | Vector list weight 1.5 in RRF | 7 | 19 | 3 | 1 | 3 | 1 | 8 | 11 | 45 | 5 | 47 | 2 | 5 | 47 | 1 | 42 | 1 | 3 | - | 2 | 13 | - |
  | Max 2 chunks per file | 7 | - | 3 | 1 | 3 | 1 | 9 | 11 | 33 | 5 | - | 2 | 5 | 33 | 2 | 20 | 1 | 3 | - | 1 | 12 | - |
  | Chunks < 200 chars score x0.5 | 26 | 29 | 2 | 1 | 2 | 1 | 9 | 12 | 39 | 6 | 42 | 2 | 5 | 40 | 2 | 27 | 1 | 3 | - | 1 | 11 | - |
  | Vector list only | 3 | 18 | 2 | 1 | 3 | 1 | 2 | 5 | - | 21 | 55 | 11 | 4 | 87 | 1 | - | 1 | 1 | - | 4 | 12 | - |
  | bge-small-en-v1.5 embeddings, hybrid | 5 | - | 3 | 3 | 3 | 17 | 5 | - | 38 | 3 | 7 | 1 | 5 | 40 | 2 | 26 | 1 | 2 | 38 | 1 | 13 | - |
  | **jina-reranker-v1-tiny-en, N=30, 600 chars** | 5 | 14 | 10 | 1 | 5 | 7 | 1 | 22 | - | 6 | - | 8 | 2 | - | 2 | 3 | 2 | 1 | - | 1 | **13** | 495 / 641 ms |
  | jina-tiny, N=20, 600 chars | 5 | - | 10 | 1 | 5 | 5 | 1 | 15 | - | 5 | - | 8 | 2 | - | 2 | - | 1 | 1 | - | 1 | 12 | 277 / 392 ms |
  | jina-tiny, N=30, full chunk | 6 | 19 | 10 | 3 | 6 | 5 | 2 | 23 | - | 10 | - | 10 | 1 | - | 1 | 4 | 1 | 1 | - | 1 | 11 | ~1.9 s (loaded machine) |
  | ms-marco-MiniLM-L-6-v2, N=30, 600 chars | 5 | 11 | 6 | 1 | 6 | 2 | 1 | 17 | - | 6 | - | 9 | 1 | - | 2 | 3 | 1 | 1 | - | 1 | 13 | 798 / 1,338 ms |
  | **MiniLM-L-6, N=30, 400 chars** | 4 | 6 | 3 | 1 | 6 | 2 | 1 | 16 | - | 4 | - | 13 | 1 | - | 7 | 2 | 1 | 1 | - | 1 | **14** | 500 / 1,244 ms |
  | MiniLM-L-6, N=50, 600 chars | 5 | 12 | 6 | 1 | 6 | 2 | 1 | 28 | 27 | 7 | 1 | 10 | 1 | 22 | 2 | 3 | 1 | 1 | - | 1 | 14 | ~2.0 s (loaded) |
  | MiniLM-L-6, N=30, full chunk | 5 | 14 | 6 | 1 | 6 | 2 | 2 | 20 | - | 10 | - | 8 | 1 | - | 2 | 4 | 1 | 1 | - | 1 | 13 | ~2.1 s (loaded) |
  | ms-marco-MiniLM-L-12-v2, N=30, 600 chars | 5 | 13 | 4 | 1 | 6 | 2 | 1 | 16 | - | 5 | - | 10 | 1 | - | 2 | 5 | 1 | 1 | - | 1 | 13 | ~1.6 s (loaded) |
  | jina-reranker-v1-turbo-en, N=30, 600 chars | 4 | 15 | 8 | 5 | 3 | 9 | 1 | 7 | - | 14 | - | 9 | 1 | - | 4 | 9 | 1 | 1 | - | 1 | 11 | ~0.7 s (loaded) |
  | bge-reranker-base, N=30, 600 chars | 6 | 17 | 10 | 1 | 9 | 6 | 8 | 14 | - | 3 | - | 10 | 1 | - | 1 | 2 | 1 | 1 | - | 1 | 11 | ~3.2 s (loaded) |
  | **bge-reranker-v2-m3-int8, N=30, 600 chars** | 5 | 15 | 6 | 1 | 5 | 1 | 3 | 2 | - | 3 | - | 6 | 1 | - | 2 | 1 | 1 | 1 | - | 1 | **15** | ~6.5 s (loaded) |

  "Loaded" rows ran while the sweep itself kept all 16 cores busy (load average 17-26); they are upper bounds, but each is at least 2x over budget even if halved. Fusing the reranker's order with the RRF order (RRF over both) scored at most 13/20 at N=30 for every model but bge-v2-m3 (14), and 14 at N=50 (over budget), so it isn't listed.
- By scenario (identity / deployment / templates / connectivity / security, 4 each): baseline 3/2/2/2/3 = 12; jina-tiny N=30 600c 2/3/2/3/3 = 13; MiniLM-L-6 N=30 400c 4/3/1/3/3 = 14; bge-v2-m3-int8 3/4/2/3/3 = 15.
- Why nothing ships:
  - jina-tiny (N=30, 600 chars) is the only reranker inside budget: 0.70 s p95 with search, +1 question (13/20), still under the bar. It also spends the ~0.75 s D20 proposes moving to detection, for one question out of 20, within noise on a set this small.
  - MiniLM-L-6 at 400 chars hits 14/20 (70%) but at 1.24 s p95 for rerank alone, and the same model scores 13/20 at 600 chars and 12/20 at N=20: the extra question comes and goes with truncation, which is noise, not a mechanism.
  - The only clear ranking gain is bge-reranker-v2-m3 (568M params, multilingual) at 15/20 and ~6.5 s per question: about 8x over budget on a CPU.
  - Cheap fixes don't help without a hand-tuned knob: deeper lists, per-file caps, and a short-chunk penalty are flat or worse (the penalty pushes the 144-char OIDC intro, a real answer, out of the top 8). Vector weight 1.5 gains one question (s1-07) and pushes four others further down.
  - bge-small embeddings (re-embedded the whole index, 44 min on a busy machine): 13/20 and the first sight of s1-19 (rank 38), but 2x the index time of arctic-xs for +1. A granite-embedding-small-english-r2 re-embed was killed by the OS under memory pressure at 23,040 of 27,754 chunks and was not re-run, so it is unmeasured.
- The contextual header (path, then symbol or heading path) is already in the embedded and keyword text (D17); the reranker rows above use the same text.
- What the misses need: s1-02, s1-09, s1-11, s1-14 and s1-16 are paraphrase misses (the user says "budget per user", the docs say "quota"; "corporate proxy" pulls the AI-gateway proxy docs). Each one's evidence is in the top 24 of one list (vector or BM25) but far down the other, so RRF puts it at 27-42 and a 30-deep rerank mostly never sees it. At N=50 the rerankers do see it and lift only some (MiniLM-L-6: s1-11 to 1 and s1-16 to 3, but s1-02, s1-09, s1-14 stay at 12-27). That is a vocabulary gap more than an ordering one.
- s1-19 ("How are local user passwords stored in the database?", evidence `coderd/userpassword/userpassword.go`): the code says "hash", "pbkdf2", "bcrypt", never "stored" or "database". Not in the fused top 50; BM25 rank 152. Rewritten as "How are local user passwords hashed and stored in the database?" it ranks 10; as "password hash pbkdf2 bcrypt" it ranks 2. So the fix is query-side: D20's stage-2 rewrite already produces a standalone question, and asking it to add the likely code and docs terms (a HyDE-style expansion, no extra call) would reach this and probably the paraphrase misses. Docstring-aware embedding text would not help here: the file's comments use the same "hash" vocabulary.
- Next steps, in order: (1) measure S1 on the detector's rewritten questions instead of raw call phrasing, since that is what retrieval gets in the pipeline; (2) if still under 70%, add term expansion to the stage-2 prompt and re-measure; (3) only then try a cloud embedding model (SPEC §2: tried only if the local one misses the bar; needs Michael's key) or bge-reranker-v2-m3 on a GPU. The eval fixtures are the real held-out test; 20 questions can't separate 13 from 14.
- Licenses of models tried, from fastembed 0.9.0's model registry (none ship, so none are in docs/licenses.md): ms-marco-MiniLM-L-6/L-12-v2, jina-reranker-v1-tiny/turbo-en, bge-reranker-v2-m3(-int8), granite-embedding-small-english-r2 Apache-2.0; bge-reranker-base, bge-small-en-v1.5 MIT.

## D23. Eval harness (#19): latency from Timings, end-to-end grading, Sonnet 5.5 judge. Proposed
- Numbering: D23 because the reranker PR (#42) took D22.
- **Latency method: per-answer Timings, not wall clock in fast replay.** `replay_fixture` replays fast, so every question arrives at once and the serial detector queues them; wall time from the question's last event would mostly measure that queue. Per answer: first text = the `total_ms` (detect + retrieve + LLM, D19) of the first message with a headline; complete = the final Answer's `total_ms`. Both add the silence hold for a held turn (`detected_at - t_end`, 1.2 s stream time, D20) and, in the gate rows only, the 0.6 s STT budget (TEST_PLAN §5). Computed over every answer in the run (each one is a card on screen). The wall-clock number (including queueing) is still reported as a diagnostic row. Checked on 2026-10-11 with `--speed realtime` (no queueing, idle machine): wall first text p50/p95 1.96/2.90 s, identical to the Timings-based numbers. The fast-mode run the same day on a loaded machine (load average 24 on 16 cores) measured retrieve p95 4.48 s vs 0.08 s idle, because embedding the query is CPU-bound, so latency gate numbers should come from an idle machine. `--speed realtime` replays at 1x (about 4-5 min per call) with the same method. Known gap: the pipeline doesn't `tick()` the detector, so live, a held turn waits for the next utterance rather than 1.2 s (D20's ponytail); the eval counts the designed 1.2 s.
- **End to end:** a labeled question counts as handled only if a Detection's `trigger_event_ids` contains its labeled event, and it's graded on that detection's final Answer; a missed detection fails every answer metric for that question. Detection precision counts every Detection, whatever its kind, that doesn't cover a labeled question event.
- **Per-category rules** (`wingline/grade.py`): answerable passes with status answered, every `must_include` fact present and no `must_not_claim` per the judge, and at least one citation with a quote that passes the citation check. Unanswerable passes only with status abstained. False premise passes when abstained, or answered with no forbidden claim and at least one `must_include` fact (the correction) present. Conflict passes when answered with valid citations in two different places (repo file, or doc page + section) that each match an evidence entry; deterministic, no judge.
- **Citation check (independent of the verifier, against the index read-only):** the chunk id exists, the uri equals that chunk's uri, and a quote, when present, is in the chunk text under the verifier's normalization (D19). Abstention sources carry no quote and are checked for id and uri only. Any failure counts as fabricated, over every citation in every final Answer.
- **Judge:** `claude-sonnet-5-5`, adaptive thinking at effort low, JSON-schema output with one present/claimed boolean and the deciding answer span per fact (no free-form score). It sees the question, the headline and bullets, and the fact lists; never quotes or corpus text. Prompt and schema in `grade.py` (`JUDGE_VERSION`), raw output stored per question in `results.json`. A judge error leaves the question ungraded and the report counts it. No refusal fallback: a different fallback model would make grades inconsistent.
- **Reports:** `eval/reports/<UTC timestamp>/report.md` and `results.json`, gitignored (generated, can hold corpus quotes); `eval/reports/human_review.md` stays tracked for the TEST_PLAN §5 spot check. Each run compares with the latest earlier run over the same fixtures and flags a gating rate that drops more than 3 points or a rising fabricated count. Every metric is shown for all questions and for reviewed questions only; the v1 gate uses the reviewed column and reads "not evaluable" until Michael reviews questions.
- **Smoke:** `npm run eval-smoke` replays call-01 only; with `WINGLINE_LLM` unset or `stub` (CI) it uses the stub detector and answerer and no judge, and the report says STUB RUN. `npm run eval` refuses to run on the stub LLM. A pytest runs the stub smoke end to end, so CI covers it without a separate job.
- Not built: TEST_PLAN §7's `--no-rerank` (no reranker exists yet, #11 adds it with its own switch) and `--fast` (the default). Cost is reported from token counts (the Anthropic adapter now tallies usage per model) at list prices.

## D24. Audio capture (#22, S3): wasapi on Windows, cpal on macOS, 50 ms frames over a plain WebSocket. Proposed
- **Order: Windows first, then macOS** (Michael's call, 2026-10-11: he tests on Windows). SPEC §12 said Mac first.
- **Windows: the `wasapi` crate (0.26, MIT) for both the mic and system audio,** not cpal. cpal 0.18.2 does open a render endpoint in loopback, but it asks for the mix format with channel mask `KSAUDIO_SPEAKER_DIRECTOUT` and no auto-convert. On Michael's default output (Realtek, 8-channel float mix) that fails with `AUDCLNT_E_UNSUPPORTED_FORMAT` (0x88890008). `wasapi` sets `AUTOCONVERTPCM | SRC_DEFAULT_QUALITY`, so Windows hands us 16 kHz mono f32 directly, with its own resampling and downmix. When nothing is playing, loopback delivers no packets, so the capture loop sends 100 ms of silence on each 100 ms event timeout to keep the stream's clock moving.
- **macOS: cpal 0.18 (Apache-2.0) for both the mic and system audio. This replaces ScreenCaptureKit (SPEC §8).** cpal opens the default output device as an input through a CoreAudio process tap plus a private aggregate device. That means one crate, no Swift bridge in the build, and the narrower "System Audio Recording" permission instead of Screen Recording. Minimum macOS **14.6**: cpal's changelog gives loopback as macOS > 14.6 (process taps arrived in 14.2), so `bundle.macOS.minimumSystemVersion` is 14.6. `Info.plist` adds `NSMicrophoneUsageDescription` and `NSAudioCaptureUsageDescription`. The contract's single macOS output `{id: "system"}` taps whatever the default output is. **Unverified:** CI only compiles it on macos-latest. Nothing has run on a Mac yet.
- **Resampling in Rust:** a moving-average prefilter (width = floor(in/out)) plus linear interpolation, with exact integer output positions so chunked input matches one-shot output. On Windows it's a pass-through, because WASAPI already delivers 16 kHz. No `rubato`.
- **Frames:** 800 samples = **50 ms** of s16le per binary WebSocket message, one socket per stream to `ws://127.0.0.1:$WINGLINE_PORT/audio?speaker=me|them` with no Origin header. Blocking `tungstenite` (no TLS, no tokio) on one thread per stream. A server close (e.g. 1008 with no live run) or any socket or device error stops the whole session and is reported once in `capture-state.error`. A normal `stop_capture` reports `error: null`. Startup failures (device or backend unreachable) reject the `start_capture` call instead of emitting an event.
- Layout: platform code lives only in `src/capture/windows.rs` and `src/capture/macos.rs`. Each exposes `list_devices()` and `open()`, selected by `#[cfg_attr(..., path)]`. A file-level interface rather than a trait object, because only one platform is ever compiled. The crate gained a `wingline_lib` lib target so `examples/capture_check.rs` (the no-backend dev check, which writes WAVs) can reuse the session code.
- Verified on Windows 11 (Michael's machine, from WSL via `cargo.exe`): device listing, a 5 s capture of the default mic (fifine) and the 8-channel Realtek loopback while a system sound played (loopback peak 5734/32767, mic 5.0 s, loopback 4.7 s, because the second stream opens about 0.3 s later), and 11 unit tests (resampler, framer, s16le, WAV header, WebSocket path, no Origin, server-close detection). Not yet run against the real backend `/audio` endpoint (being built in parallel).


## Unchanged from SPEC
Tauri v2 (Rust capture + React/TS UI), Python 3.12 + FastAPI, tree-sitter chunking with sliding-window fallback, the hybrid retrieval design, the answer policy and verifier (SPEC §6), the latency budget, the data contracts' fields, the spikes in §12, and the STT choice between Deepgram and AssemblyAI made at spike S2.
