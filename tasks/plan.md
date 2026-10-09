# Wingline build plan: M0 and M1

Source of truth: PRD.md, SPEC.md, TEST_PLAN.md, CLAUDE.md, docs/decisions.md.
**Task tracking lives in GitHub**, not in this file: https://github.com/michaelvp411/wingline/issues, with one milestone per M0–M5. Each issue carries its acceptance criteria and verify step. This file holds only the approach, the order, and the risks.

## Dependency graph

```
M0  T0.1 repo scaffold ──┬── T0.2 backend skeleton ──┬── T0.3 contract types
                         │                           └── T0.4 provider interfaces + stubs
                         └── T0.5 desktop skeleton
    T0.6 CI (macOS + Windows) needs T0.2–T0.5        T0.7 license inventory
    ── M0 gate: clean checkout green on macOS + Windows CI

M1  T1.1 seed fetch + lock ── T1.2 ingestion/chunking ── T1.3 store + hybrid retrieval
        ── S1 retrieval spike (>= 70% top-8, else fix before any UI)
    S4 LLM latency spike (needs ANTHROPIC_API_KEY) ── T1.4 LLM adapters
    T1.4 ── T1.5 question detector
    T1.3 + T1.4 ── T1.6 answer service (verifier, confidence, abstention)
    T1.5 + T1.6 ── T1.7 ReplaySource + pipeline + WebSocket API ── T1.8 console UI
    T1.1 ── T1.9 fixtures (5 calls, ~50 questions, ground truth from the corpus)
    T1.7 + T1.9 ── T1.10 eval harness + graders + report
    ── M1 gate: `npm run eval` on macOS + Windows, real numbers for every TEST_PLAN §4 metric
    ── checkpoint: Michael reviews ground truth (table: question, key facts, evidence)
```

## Order and parallelism

1. M0 is sequential up to T0.2. After that, T0.3, T0.4 and T0.5 are independent, then CI.
2. M1 retrieval comes first because "retrieval quality is the product". No answer or UI work starts until S1 passes or its failure is understood.
3. Once T1.1 lands, fixture writing (T1.9) can run alongside the pipeline work. Ground truth is written only by reading the pinned corpus, never from memory.
4. The UI (T1.8) comes after the pipeline works headless, since the eval harness doesn't need it.

## Verification checkpoints

- After each task: its issue's verify command passes locally and in CI.
- After S1 and S4: the result is written to docs/decisions.md with the numbers.
- End of M0 and M1: gate numbers reported in the milestone's closing comment.

## Risks

| Risk | Mitigation |
|---|---|
| S1 retrieval under 70% top-8 | Fix chunking (symbol-level Go/TS via tree-sitter, docs by heading) and the identifier-extraction query before building on it |
| Local embeddings too weak for code | Only then does S1 add a voyage-code-3 adapter and compare; switching is a config change behind the Embedding interface |
| sqlite-vec is pre-1.0 | All SQL sits in one store module |
| Development happens in WSL, but Tauri needs native Windows or Mac to build | The backend and eval run anywhere. Run the desktop app from Windows PowerShell or the Mac; CI is the gate |
| Audio capture is the highest-risk component (M3) and needs Michael's hardware | Optional early capture spike (S3) on the Mac during M1 if Michael has time, since it doesn't block M1 |
| LLM judge drift | Deterministic graders wherever possible; the judge returns per-fact booleans only; the human spot check in M2 |

## Human inputs needed (as late as possible)

- `ANTHROPIC_API_KEY` for S4, before T1.4.
- `VOYAGE_API_KEY`, only if local embeddings miss the S1 bar.
- STT keys (`DEEPGRAM_API_KEY`, `ASSEMBLYAI_API_KEY`) for S2, not needed until M3.
- Ground-truth review after the M1 gate.
