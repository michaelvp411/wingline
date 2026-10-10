# Wingline: Seeded Test and Eval Plan (v0)

Purpose: a repeatable way to measure whether the app answers technical questions correctly, with citations, fast enough, without needing a live call. The same fixtures drive three levels of test: automated replay (CI), replay in the desktop app (demo), and live audio (manual, on Mac and Windows).

## 1. Seed corpus (the stand-in "company")

- Source: the public Coder open-source repository and its public documentation. Placeholder only.
- Fetched by `seed/fetch_seed.py` (`npm run seed`), pinned to an exact commit recorded in `seed/SEED_LOCK` (Claude Code chooses a recent commit at build time and records the sha and date). The corpus is not committed to this repo.
- Check the license of what is ingested and record it in `seed/README.md`. Fixtures may paraphrase and quote short excerpts only.
- Ingest config: `seed/sources.toml` lists the repo paths and docs folders to include, plus excludes (vendored code, generated files, binaries, lockfiles).
- Public material only. No internal or customer material from any employer, ever.

## 2. Fixtures: five synthetic sales calls

Each call is a transcript of a fictional prospect and the SE, written to sound like real technical conversation: interruptions, vague phrasing, pronouns ("does it do that?"), and questions embedded in longer statements. Target 8 to 14 questions per call, roughly 50 total.

Call scenarios (adjust after reading the seed docs; topics must be answerable or deliberately unanswerable from the corpus):
1. Identity and access: SSO/OIDC, roles, permissions, audit trail.
2. Deployment: self-hosting, air-gapped installs, upgrades, high availability.
3. Developer environments as code: templates, provisioning, resource lifecycle.
4. Connectivity and network: how clients connect, relays, firewalls, proxies, ports.
5. Security and compliance posture: secrets handling, logging, telemetry, extensibility and APIs.

Question mix across the whole set (each question carries a `category`):
- Answerable (about 65%): evidence exists in the corpus.
- Unanswerable (about 15%): the corpus does not say. Correct behavior is to abstain.
- False premise (about 10%): the question assumes a feature or behavior that doesn't exist. Correct behavior is to correct the premise with citation or abstain.
- Conflicting sources (about 10%): docs and code or two docs disagree. Correct behavior is to surface both with citations.

Also include non-question utterances and rhetorical or social questions ("Can you hear me okay?") so detection precision is tested.

## 3. Fixture format

Path: `eval/fixtures/<call-id>.json`

```
{
  "id": "call-01-identity",
  "title": "string",
  "seed_lock": "<sha from seed/SEED_LOCK this was written against>",
  "events": [
    { "t": 12.4, "speaker": "them", "text": "string", "is_final": true }
  ],
  "labels": {
    "question_events": [ { "event_index": 7, "qid": "q03" } ],
    "non_question_events": [ 3, 4, 5 ]
  },
  "questions": [
    {
      "qid": "q03",
      "category": "answerable | unanswerable | false_premise | conflict",
      "standalone_question": "string",
      "must_include": ["short key fact 1", "key fact 2"],
      "must_not_claim": ["optional wrong claim to catch"],
      "evidence": ["repo://...#L10-L30", "doc://..."],
      "notes": "author note, e.g. why this is hard"
    }
  ]
}
```

Rules for writing ground truth:
- Claude Code authors ground truth by reading the pinned corpus, and every answerable question must list the exact evidence locations. Never write an answer key from memory.
- Michael reviews and corrects the ground truth for every question. He is the product expert and this review is a required human checkpoint (see CLAUDE.md). Unreviewed questions are marked `"reviewed": false` and excluded from the gate.
- Keep `must_include` to atomic facts. Grading checks facts, not wording.

## 4. Metrics and targets

| Metric | Definition | Target |
|---|---|---|
| Answer accuracy | Answerable questions answered correctly (all `must_include` facts present, nothing in `must_not_claim`) with at least one valid citation | at least 85% |
| Fabricated citations | Citations whose chunk id doesn't exist or whose quote isn't in the chunk | 0 |
| Abstention correctness | Unanswerable questions that abstain | at least 90% |
| False-premise handling | False-premise questions that correct the premise or abstain | at least 80% |
| Conflict handling | Conflict questions that cite both sources | at least 70% (tracked, not gating in v1) |
| Detection recall | Labeled question events that produce a Detection | at least 90% |
| Detection precision | Detections that match a labeled question event | at least 80% |
| Latency, first text | End of question to first visible text, p50 | at most 3.0s |
| Latency, complete | End of question to complete answer on screen, p95 | at most 5.0s |

The v1 gate is: answer accuracy, zero fabricated citations, abstention correctness, and both latency numbers. The others are reported every run. Targets are starting values to tune after the first eval run, not promises.

## 5. Graders

- Automated, deterministic: citation validity (chunk ids exist in the retrieved set, quote appears verbatim in the chunk), schema validity, latency, abstain versus answer status.
- LLM judge for correctness: given the answer and the `must_include` / `must_not_claim` lists, return per-fact present/absent. The judge sees facts, not the original corpus, and never outputs a free-form score.
- Human spot check: Michael reviews a random 20% of judged answers each milestone and records disagreements in `eval/reports/human_review.md`. If judge and human disagree on more than 10% of reviewed items, fix the judge before trusting its numbers.
- Latency in replay is pipeline latency from the final transcript event. Add the 0.6s STT budget when comparing to the 5.0s target. Live runs measure the true end to end number.

## 6. The three levels of test

Level 1, automated replay (CI and local):
- `npm run eval` ingests the seed corpus (cached), replays all fixtures in fast mode, grades, and writes `eval/reports/<timestamp>.md` plus a JSON file with every Answer and its timings.
- `npm run eval-smoke` runs one fixture in under a few minutes for quick checks.
- Runs on Mac and Windows (use the project's task runner so both work).
- Reports compare against the previous run and flag regressions of more than 3 points on any gating metric.

Level 2, replay in the desktop app:
- The console's "Replay a call" picker plays a fixture at 1x speed through the real app UI. This is the demo and the visual check, on both OSes, with no audio hardware.

Level 3, live audio (manual, on Michael's Mac then Windows):
- `scripts/make_audio_fixtures` generates audio for each fixture with a TTS voice for "them" lines (and a second voice for "me" lines), saved under `eval/audio/` (gitignored, regenerated on demand).
- Procedure: start the app in live mode, play the "them" audio file through the system output while the app captures system audio, and read the console. Optionally speak the "me" lines.
- Pass criteria: live accuracy within 5 points of the Level 1 result on the same fixture, word error rate of the live transcript against the fixture script at most 10%, and measured end-to-end latency p95 at most 5.0s.
- Record the results in `eval/reports/live-<os>-<date>.md`.

## 7. Eval harness deliverables (Claude Code builds these in Milestone 1)

- `eval/run.py` with flags: `--fixtures`, `--fast`, `--realtime`, `--no-rerank`, `--model`.
- Graders as described in section 5.
- Report generator with a per-category breakdown, a list of failures with the retrieved chunks, and latency histograms per stage.
- A `fixtures/README.md` explaining how to add a call and how ground truth is reviewed.
