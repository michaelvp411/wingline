# CLAUDE.md: Wingline build brief

You are building Wingline: a self-hostable desktop console that listens to a technical sales engineer's call audio and shows cited, low-latency answers from the company's code and docs. Read PRD.md, SPEC.md, and TEST_PLAN.md fully before writing code. They are the source of truth. If they conflict with this file, stop and ask Michael.

## Working rules

- Tasks may run in parallel, including across milestones, whenever their dependencies allow (see tasks/plan.md and the GitHub issues). A milestone is done only when its gate passes, and gates are passed in order. Report each gate result (numbers, not adjectives) when it passes.
- Run the spikes in SPEC section 12 before building on their assumptions, and record each result in docs/decisions.md.
- Never write ground truth from memory. Every answerable fixture question cites exact evidence from the pinned seed corpus.
- Never invent a citation, test result, or metric. If something wasn't measured, say so.
- Keep both Mac and Windows working from M1 on. Don't add platform-specific code outside the capture layer.
- License is AGPL-3.0. Fetch the official license text from gnu.org for LICENSE; don't retype it. Add SPDX headers to source files. Check dependency licenses for compatibility and list them in docs/licenses.md.
- No telemetry. Secrets only via environment or keychain. Never commit keys, the seed corpus, or generated audio.
- Public material only for the seed corpus and fixtures. Nothing internal to any company.
- Keep the repo runnable: README with setup for Mac and Windows, `npm run` scripts (cross-platform, see docs/decisions.md D4) for dev, test, eval, eval-smoke.
- Commit small and often. Keep decisions that deviate from the spec in docs/decisions.md with a one-line reason.

## Milestones and gates

M0. Scaffold. Monorepo layout from SPEC section 11, AGPL LICENSE, CI, local SQLite index store (D1), shared Pydantic contract types with exported JSON Schema and TS types (D3), provider interfaces (TranscriptSource, STT, LLM, Embedding) with stub implementations.
Gate: clean checkout builds and passes CI on Mac and Windows.

M1. Replay end to end plus eval harness. Seed fetch script and lock file, ingestion, hybrid retrieval, question detector, answer service with verifier and abstention, ReplaySource, console UI with transcript, answer card and "Replay a call" picker, eval harness and graders per TEST_PLAN, and the first five fixtures with draft ground truth.
Gate: `npm run eval` runs on both OSes and writes a report with every metric in TEST_PLAN section 4. Numbers can be below target at this point, but they must be real. Then pause for the human checkpoint below on ground truth.

M2. Quality loop. Tune chunking, retrieval, prompts, thresholds, and the model tier until the v1 gate in TEST_PLAN section 4 passes on reviewed fixtures: answer accuracy at least 85%, zero fabricated citations, abstention correctness at least 90%, p50 first text at most 3.0s and p95 complete at most 5.0s (replay latency plus the 0.6s STT budget).
Gate: two consecutive eval runs pass the v1 gate, with report and human spot-check notes.

M3. Live capture on macOS. Audio capture (mic as "me", system audio as "them"), the chosen streaming STT adapter, LiveCaptureSource, device selection UI, visible capturing indicator, audio fixture generator.
Gate: Level 3 live test from TEST_PLAN passes on Michael's Mac: accuracy within 5 points of Level 1, word error rate at most 10%, end-to-end p95 at most 5.0s. Michael runs the test; you prepare the exact procedure and the results template.

M4. Live capture on Windows. Same gate on Michael's Windows machine.

M5. Packaging and docs. Signed and notarized builds where possible (document what's needed if not), README with the data-egress statement from SPEC section 10, setup guides, a "how to index your own repos and docs" guide, contribution notes.
Gate: a fresh machine can install, point at a repo, and get answers following the README alone.

"Completed built app" means M3 on Mac passing. M4 and M5 follow. Expect a few rounds on live capture, since OS permissions, signing, and real audio behave differently than the spec assumes.

## Human checkpoints (stop and ask Michael)

1. After M1: review ground truth for all fixture questions. He is the product expert. Present them in a compact table (question, expected key facts, evidence links) so review is fast. Unreviewed questions stay out of the gate.
2. API keys needed: Anthropic (LLM), an embedding provider if not local, and the chosen STT provider. Ask when first needed, with the exact environment variable names.
3. M3 and M4: live tests need Michael at his machines. Give him numbered steps and a results template.
4. Before opening the repo to contributors or publishing publicly: a CLA decision, and a trademark clearance search on "Wingline" by an attorney (a preliminary web and USPTO check found no software conflicts, but it was not a legal clearance). Use the name freely in code and docs until then, and keep it in one place (package names, app title) so a rename stays cheap.

## Prefer, don't over-engineer

v1 is single-user, single-machine plus a local backend. Skip multi-tenant auth, admin UIs, and analytics. Spend the effort on retrieval quality, abstention, latency, and the eval harness, because those are the product.
