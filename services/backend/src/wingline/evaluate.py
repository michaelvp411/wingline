# SPDX-License-Identifier: AGPL-3.0-or-later
"""Eval harness (TEST_PLAN §4-§7): replay fixtures, grade, write a report.

    npm run eval            # all fixtures, real detector + answerer + judge (needs the key)
    npm run eval-smoke      # one fixture; stubs when WINGLINE_LLM is unset or "stub"

Writes eval/reports/<UTC timestamp>/report.md and results.json (gitignored) and compares
with the latest earlier run over the same fixtures. Grading rules: grade.py and D23.
"""

import argparse
import asyncio
import json
import math
import os
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from wingline import grade, pipeline
from wingline.contracts import Answer, Citation
from wingline.env import load_env
from wingline.sources.replay import Fixture

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "eval" / "fixtures"
REPORTS = ROOT / "eval" / "reports"
SMOKE = ["call-01-identity"]
STT_BUDGET_MS = 600  # TEST_PLAN §5: added to replay latency for the gate comparison
# $ per million tokens (input, output), Anthropic list prices as of 2026-10.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

# (key, label, target, higher is better, v1 gate) per TEST_PLAN §4.
METRICS = [
    ("answer_accuracy", "Answer accuracy", 0.85, True, True),
    ("fabricated_citations", "Fabricated citations", 0, False, True),
    ("abstention", "Abstention correctness", 0.90, True, True),
    ("false_premise", "False-premise handling", 0.80, True, False),
    ("conflict", "Conflict handling", 0.70, True, False),
    ("detection_recall", "Detection recall", 0.90, True, False),
    ("detection_precision", "Detection precision", 0.80, True, False),
    ("first_text_p50_s", "Latency, first text p50 (+0.6 s STT)", 3.0, False, True),
    ("complete_p95_s", "Latency, complete p95 (+0.6 s STT)", 5.0, False, True),
]
CATEGORY_METRIC = {
    "answerable": "answer_accuracy",
    "unanswerable": "abstention",
    "false_premise": "false_premise",
    "conflict": "conflict",
}


class _FirstText:
    """Wraps an answerer to record, per detection, the total_ms of the first message
    carrying a headline: the moment the card first shows text (SPEC §6)."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.first_ms: dict[str, float] = {}

    async def answer(self, detection, detect_ms: float = 0.0):
        async for a, final in self.inner.answer(detection, detect_ms):
            if a.headline and detection.id not in self.first_ms:
                self.first_ms[detection.id] = a.timings.total_ms
            yield a, final


def pct(xs: list[float], q: float) -> float | None:
    """Nearest-rank percentile."""
    if not xs:
        return None
    s = sorted(xs)
    return s[max(0, math.ceil(q * len(s)) - 1)]


def grade_fixture(fx: Fixture, res: pipeline.ReplayResult, first_ms: dict, stub: bool, get):
    """Deterministic grading of one replay: (question rows, detection rows, answer rows).
    Judge fields are filled in later by judge_rows()."""
    label_id = {lab.qid: res.events[lab.event_index].id for lab in fx.labels.question_events}
    non_q_ids = {res.events[i].id for i in fx.labels.non_question_events}
    t_end: dict[str, float] = {}
    for e in res.events:
        t_end[e.id] = max(t_end.get(e.id, 0.0), e.t_end)
    answers = {a.detection_id: a for a in res.answers}

    detections = []
    for d in res.detections:
        qids = [q for q, eid in label_id.items() if eid in d.trigger_event_ids]
        detections.append(
            {
                "fixture": fx.id,
                "id": d.id,
                "kind": d.kind,
                "question_text": d.question_text,
                "trigger_event_ids": d.trigger_event_ids,
                "qids": qids,
                "on_non_question": any(i in non_q_ids for i in d.trigger_event_ids),
            }
        )
    det_by_id = {d.id: d for d in res.detections}

    answer_rows = []
    for a in res.answers:
        d = det_by_id[a.detection_id]
        # The silence rule (D20) holds an unfinished turn 1.2 s of stream time before
        # stage 2; detected_at records that, so add it. Stub detections use wall time.
        # ponytail: counts the designed 1.2 s, not live behavior (the pipeline doesn't
        # tick() the detector, so live a held turn waits for the next utterance); switch to
        # measured wall time once the pipeline ticks on its STT clock.
        last = max((t_end[i] for i in d.trigger_event_ids), default=d.detected_at)
        hold = 0.0 if stub else max(0.0, (d.detected_at - last) * 1000)
        t = a.timings
        answer_rows.append(
            {
                "fixture": fx.id,
                "detection_id": a.detection_id,
                "status": a.status,
                "hold_ms": hold,
                "detect_ms": t.detect_ms,
                "retrieve_ms": t.retrieve_ms,
                "llm_first_token_ms": t.llm_first_token_ms,
                "llm_total_ms": t.llm_total_ms,
                "first_text_ms": hold + first_ms.get(a.detection_id, t.total_ms),
                "complete_ms": hold + t.total_ms,
                "wall_first_text_ms": res.first_text_ms.get(a.detection_id),
                "citations": [
                    c.model_dump() | {"problem": grade.check_citation(c, get) if get else None}
                    for c in a.citations
                ],
            }
        )

    rows = []
    for q in fx.questions:
        d = next((x for x in res.detections if label_id.get(q.qid) in x.trigger_event_ids), None)
        a = answers.get(d.id) if d else None
        row = next((r for r in answer_rows if d and r["detection_id"] == d.id), None)
        rows.append(
            {
                "fixture": fx.id,
                "qid": q.qid,
                "category": q.category,
                "reviewed": q.reviewed,
                "question": q.standalone_question,
                "must_include": q.must_include,
                "must_not_claim": q.must_not_claim,
                "evidence": q.evidence,
                "detection_id": d.id if d else None,
                "detected_question": d.question_text if d else None,
                "answer": a.model_dump() if a else None,
                "citations": row["citations"] if row else [],
                "present": None,
                "claimed": None,
                "judge_raw": None,
                "judge_error": None,
                "verdict": None,
                "why": None,
                "first_text_ms": row["first_text_ms"] if row else None,
                "complete_ms": row["complete_ms"] if row else None,
            }
        )
    return rows, detections, answer_rows


def needs_judge(row: dict) -> bool:
    a = row["answer"]
    return bool(a and a["status"] == "answered" and (row["must_include"] or row["must_not_claim"]))


async def judge_rows(rows: list[dict], judge) -> None:
    sem = asyncio.Semaphore(4)

    async def one(r: dict) -> None:
        async with sem:
            try:
                present, claimed, raw = await judge(
                    r["question"],
                    Answer.model_validate(r["answer"]),
                    r["must_include"],
                    r["must_not_claim"],
                )
                r.update(present=present, claimed=claimed, judge_raw=raw)
            except Exception as e:
                r["judge_error"] = f"{type(e).__name__}: {e}"

    await asyncio.gather(*(one(r) for r in rows if needs_judge(r)))


def apply_verdicts(rows: list[dict]) -> None:
    for r in rows:
        a = Answer.model_validate(r["answer"]) if r["answer"] else None
        valid = [
            Citation(chunk_id=c["chunk_id"], uri=c["uri"], quote=c["quote"])
            for c in r["citations"]
            if c["quote"] and not c["problem"]
        ]
        v = grade.verdict(r["category"], a, valid, r["present"], r["claimed"], r["evidence"])
        if v:
            r["verdict"], r["why"] = v.passed, v.why
        else:
            r["why"] = "not judged" + (f" ({r['judge_error']})" if r["judge_error"] else "")


def ratio(num: int, den: int) -> dict:
    return {"num": num, "den": den, "value": num / den if den else None}


def metrics(rows: list[dict], detections: list[dict], answers: list[dict], indexed: bool) -> dict:
    """Every TEST_PLAN §4 metric. Question metrics use `rows`; run metrics every answer."""
    out = {}
    for cat, key in CATEGORY_METRIC.items():
        rs = [r for r in rows if r["category"] == cat]
        judged = [r for r in rs if r["verdict"] is not None]
        out[key] = ratio(sum(r["verdict"] for r in judged), len(judged))
        out[key]["not_judged"] = len(rs) - len(judged)
    out["detection_recall"] = ratio(sum(r["detection_id"] is not None for r in rows), len(rows))
    out["detection_precision"] = ratio(sum(bool(d["qids"]) for d in detections), len(detections))
    cites = [c for a in answers for c in a["citations"]]
    fab = sum(c["problem"] is not None for c in cites)
    out["fabricated_citations"] = {"num": fab, "den": len(cites), "value": fab if indexed else None}
    p50 = pct([a["first_text_ms"] for a in answers], 0.5)
    p95 = pct([a["complete_ms"] for a in answers], 0.95)
    out["first_text_p50_s"] = {"value": (p50 + STT_BUDGET_MS) / 1000 if p50 is not None else None}
    out["complete_p95_s"] = {"value": (p95 + STT_BUDGET_MS) / 1000 if p95 is not None else None}
    return out


def passes(key: str, value) -> bool | None:
    if value is None:
        return None
    _, _, target, higher, _ = next(m for m in METRICS if m[0] == key)
    return value >= target if higher else value <= target


def gate(m: dict) -> bool | None:
    """v1 gate on the reviewed-only numbers; None when any gating metric has no data."""
    results = [passes(k, m[k]["value"]) for k, *_, g in METRICS if g]
    return None if None in results else all(results)


def compare(cur: dict, prev: dict) -> list[dict]:
    """Deltas on the all-questions numbers. A gating rate that drops more than 3 points,
    or a fabricated-citation count that rises, is a regression (TEST_PLAN §6)."""
    out = []
    for key, label, _, _, gating in METRICS:
        a, b = cur["all"][key]["value"], prev.get("all", {}).get(key, {}).get("value")
        if a is None or b is None:
            continue
        delta = a - b
        if key == "fabricated_citations":
            bad = delta > 0
        elif key.endswith("_s"):
            # ponytail: latency deltas shown, not flagged (TEST_PLAN sets no rule); flag them
            # once a latency regression threshold is agreed.
            bad = False
        else:
            bad = gating and delta < -0.03
        out.append({"metric": label, "before": b, "after": a, "delta": delta, "regression": bad})
    return out


def previous_run(out_dir: Path, meta: dict) -> Path | None:
    """Latest earlier results.json over the same fixtures, stub mode and speed."""
    runs = sorted(out_dir.glob("*/results.json"), reverse=True)
    for p in runs:
        try:
            m = json.loads(p.read_text(encoding="utf-8"))["meta"]
        except (OSError, ValueError, KeyError):
            continue
        if all(m.get(k) == meta[k] for k in ("fixtures", "stub", "speed")):
            return p
    return None


# --- report ------------------------------------------------------------------------


def fmt(key: str, m: dict) -> str:
    v = m.get("value")
    if v is None:
        if key == "fabricated_citations":
            return "not measured (no index)"
        if m.get("den") == 0:
            nj = m.get("not_judged")
            return f"n/a (0 judged, {nj} not judged)" if nj else "n/a (0 items)"
        return "not measured"
    if key == "fabricated_citations":
        return f"{v} of {m['den']} citations"
    if key.endswith("_s"):
        return f"{v:.2f} s"
    extra = f", {m['not_judged']} not judged" if m.get("not_judged") else ""
    return f"{v:.1%} ({m['num']}/{m['den']}{extra})"


def yes_no(b: bool | None) -> str:
    return "n/a" if b is None else "PASS" if b else "FAIL"


STAGES = [
    ("hold_ms", "silence hold (D20)"),
    ("detect_ms", "detect"),
    ("retrieve_ms", "retrieve"),
    ("llm_first_token_ms", "LLM first token"),
    ("llm_total_ms", "LLM total"),
    ("first_text_ms", "first text (pipeline)"),
    ("complete_ms", "complete (pipeline)"),
    ("wall_first_text_ms", "wall first text, incl. queueing"),
]
BUCKETS = [0.5, 1, 2, 3, 5]  # seconds


def latency_tables(answers: list[dict]) -> list[str]:
    head = [
        "| Stage | n | p50 | p95 | max | "
        + " | ".join(
            [
                f"<{BUCKETS[0]}s",
                *(f"{a}-{b}s" for a, b in zip(BUCKETS, BUCKETS[1:], strict=False)),
                f">={BUCKETS[-1]}s",
            ]
        )
        + " |"
    ]
    head.append("|" + "---|" * (5 + len(BUCKETS) + 1))
    for key, label in STAGES:
        xs = [a[key] / 1000 for a in answers if a[key] is not None]
        if not xs:
            continue
        counts = [sum(x < BUCKETS[0] for x in xs)]
        counts += [
            sum(lo <= x < hi for x in xs) for lo, hi in zip(BUCKETS, BUCKETS[1:], strict=False)
        ]
        counts.append(sum(x >= BUCKETS[-1] for x in xs))
        head.append(
            f"| {label} | {len(xs)} | {pct(xs, 0.5):.2f} | {pct(xs, 0.95):.2f} | {max(xs):.2f} | "
            + " | ".join(map(str, counts))
            + " |"
        )
    return head


def report(results: dict) -> str:
    meta, m_all, m_rev = results["meta"], results["all"], results["reviewed"]
    n_rev = meta["reviewed_questions"]
    L = [f"# Eval report {meta['run_id']}", ""]
    if meta["stub"]:
        L += [
            "**STUB RUN: stub detector and answerer, no judge. Numbers test the plumbing "
            "only, not the product.**",
            "",
        ]
    L += [
        f"- Commit: `{meta['git_sha']}`; fixtures: {', '.join(meta['fixtures'])}",
        f"- Models: answer `{meta['answer_model']}`, detect `{meta['detect_model']}`, "
        f"judge `{meta['judge_model']}` ({grade.JUDGE_VERSION}); replay speed {meta['speed']}",
        f"- Index: {meta['index']}",
        f"- Questions: {meta['questions']} ({n_rev} reviewed); detections "
        f"{len(results['detections'])}; answers {len(results['answers'])}; wall time "
        f"{meta['wall_s']:.0f} s; cost {meta['cost']}; load average at end {meta['load_avg']}",
        "- Latency: per-answer pipeline time from Timings (detect + retrieve + LLM to the "
        "first headline / final answer), plus the 1.2 s silence hold for held turns, plus "
        "0.6 s STT budget in the gate rows (D23). Fast-mode queueing behind the serial "
        "detector is excluded; it shows as the 'wall' row below.",
        "",
        "## Metrics (TEST_PLAN §4)",
        "",
        "| Metric | Target | All questions | Pass | Reviewed only | Pass | v1 gate |",
        "|---|---|---|---|---|---|---|",
    ]
    for key, label, target, higher, gating in METRICS:
        t = (">= " if higher else "<= ") + (f"{target:.0%}" if 0 < target < 1 else f"{target}")
        t += " s" if key.endswith("_s") else ""
        L.append(
            f"| {label} | {t} | {fmt(key, m_all[key])} | {yes_no(passes(key, m_all[key]['value']))}"
            f" | {fmt(key, m_rev[key])} | {yes_no(passes(key, m_rev[key]['value']))} |"
            f" {'yes' if gating else 'no'} |"
        )
    g = results["gate"]
    L += [
        "",
        f"**v1 gate (reviewed questions only): {yes_no(g) if g is not None else 'not evaluable'}**",
    ]
    if n_rev == 0:
        L.append(
            "No question is reviewed yet (all `reviewed: false`), so the gate can't be "
            "evaluated. The all-questions numbers grade against draft ground truth."
        )
    L += [
        "",
        "Run-wide metrics (fabricated citations, precision, latency) are over every "
        "answer in the run and are the same in both columns.",
        "",
    ]

    if results.get("compare"):
        L += [
            f"## Compared with {results['compare_to']}",
            "",
            "| Metric | Before | After | Delta | |",
            "|---|---|---|---|---|",
        ]
        for c in results["compare"]:
            L.append(
                f"| {c['metric']} | {c['before']:.3f} | {c['after']:.3f} | "
                f"{c['delta']:+.3f} | {'REGRESSION' if c['regression'] else ''} |"
            )
        L.append("")

    L += [
        "## By category",
        "",
        "| Category | Questions | Detected | Graded | Passed |",
        "|---|---|---|---|---|",
    ]
    for cat in CATEGORY_METRIC:
        rs = [r for r in results["questions"] if r["category"] == cat]
        L.append(
            f"| {cat} | {len(rs)} | {sum(r['detection_id'] is not None for r in rs)} | "
            f"{sum(r['verdict'] is not None for r in rs)} | {sum(bool(r['verdict']) for r in rs)} |"
        )

    L += [
        "",
        "## Latency by stage (seconds, no STT budget)",
        "",
        *latency_tables(results["answers"]),
    ]

    L += [
        "",
        "## Questions",
        "",
        "| Fixture | qid | Category | Rev | Status | Facts | Forbidden | Valid cites | "
        "Verdict | First text s | Complete s |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results["questions"]:
        a = r["answer"]
        facts = f"{sum(r['present'])}/{len(r['present'])}" if r["present"] is not None else "-"
        bad = str(sum(r["claimed"])) if r["claimed"] is not None else "-"
        valid = sum(bool(c["quote"]) and c["problem"] is None for c in r["citations"])
        verdict = "-" if r["verdict"] is None else "pass" if r["verdict"] else "FAIL"
        ft = f"{r['first_text_ms'] / 1000:.2f}" if r["first_text_ms"] is not None else "-"
        ct = f"{r['complete_ms'] / 1000:.2f}" if r["complete_ms"] is not None else "-"
        L.append(
            f"| {r['fixture']} | {r['qid']} | {r['category']} | {'y' if r['reviewed'] else 'n'}"
            f" | {a['status'] if a else 'not detected'} | {facts} | {bad} | {valid} | "
            f"{verdict}: {r['why']} | {ft} | {ct} |"
        )

    fails = [r for r in results["questions"] if r["verdict"] is False]
    L += ["", f"## Failures ({len(fails)})", ""]
    for r in fails:
        a = r["answer"]
        L += [
            f"### {r['fixture']} {r['qid']} ({r['category']}): {r['why']}",
            "",
            f"- Question: {r['question']}",
            f"- Detected as: {r['detected_question'] or '(not detected)'}",
        ]
        if a:
            L.append(f"- Answer ({a['status']}, {a['confidence']}): {a['headline']}")
            L += [f"  - {b}" for b in a["bullets"]]
        for i, f in enumerate(r["must_include"]):
            got = r["present"][i] if r["present"] is not None else None
            L.append(f"- must_include [{'?' if got is None else 'x' if got else ' '}] {f}")
        for i, f in enumerate(r["must_not_claim"]):
            got = r["claimed"][i] if r["claimed"] is not None else None
            if got:
                L.append(f"- must_not_claim CLAIMED: {f}")
        L.append(
            "- Retrieved: "
            + (", ".join(f"`{u}` ({s})" for u, s in r.get("retrieved", [])) or "(not available)")
        )
        L.append(f"- Evidence: {', '.join(f'`{e}`' for e in r['evidence']) or '(none)'}")
        L.append("")

    fp = [d for d in results["detections"] if not d["qids"]]
    L += [f"## Detections not matching a labeled question ({len(fp)})", ""]
    L += [
        f"- {d['fixture']} {d['trigger_event_ids']} ({d['kind']}"
        f"{', labeled non-question' if d['on_non_question'] else ''}): {d['question_text']}"
        for d in fp
    ]
    fab = [
        (a["detection_id"], c) for a in results["answers"] for c in a["citations"] if c["problem"]
    ]
    L += ["", f"## Fabricated citations ({len(fab)})", ""]
    L += [f"- {d}: `{c['chunk_id']}` {c['uri']}: {c['problem']}" for d, c in fab]
    if results["errors"]:
        L += ["", "## Pipeline errors", "", *(f"- {e}" for e in results["errors"])]
    return "\n".join(L) + "\n"


# --- run ---------------------------------------------------------------------------


def fixture_paths(names: list[str] | None) -> list[Path]:
    if not names:
        return sorted(p for p in FIXTURES.glob("*.json") if not p.stem.startswith("sample-"))
    return [Path(n) if n.endswith(".json") else FIXTURES / f"{n}.json" for n in names]


def git_sha() -> str:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return r.stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def index_info(path: Path) -> str:
    if not path.exists():
        return f"{path} (missing)"
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    emb = db.execute("SELECT value FROM meta WHERE key = 'embedding'").fetchone()
    shas = ", ".join(f"{n}@{s[:12]}" for n, s in db.execute("SELECT name, sha FROM sources"))
    return f"{path.name}, {emb[0] if emb else '?'}, {shas}"


def cost_line(usage: dict[tuple[str, str], int]) -> str:
    total, parts = 0.0, []
    for model in sorted({m for m, _ in usage}):
        i, o = usage.get((model, "input"), 0), usage.get((model, "output"), 0)
        if model not in PRICES:
            parts.append(f"{model} {i}+{o} tokens (no price)")
            continue
        c = i / 1e6 * PRICES[model][0] + o / 1e6 * PRICES[model][1]
        total += c
        parts.append(f"{model} {i:,} in + {o:,} out = ${c:.3f}")
    return f"${total:.3f} ({'; '.join(parts)})" if parts else "$0 (no LLM calls)"


async def run(args) -> Path:
    load_env()
    llm = os.environ.get("WINGLINE_LLM", "stub")
    stub = args.stub or (args.smoke and llm == "stub")
    if not stub and llm == "stub":
        sys.exit(
            "The full eval needs WINGLINE_LLM=anthropic and ANTHROPIC_API_KEY in .env; "
            "pass --stub for a plumbing-only run."
        )
    if args.model:
        os.environ["WINGLINE_LLM_ANSWER_MODEL"] = args.model
    judge = None
    if not stub and os.environ.get("ANTHROPIC_API_KEY"):
        judge = grade.Judge(args.judge_model)
    from wingline.providers import llm_anthropic

    paths = fixture_paths(SMOKE if args.smoke and not args.fixtures else args.fixtures)
    db = pipeline.index_path()
    get = grade.chunk_lookup(db)
    t0 = time.perf_counter()
    rows, detections, answers, errors = [], [], [], []
    for p in paths:
        fx = Fixture.load(p)
        print(f"replaying {fx.id} ...", flush=True)
        if stub:
            det, ans = pipeline.StubDetector(), pipeline.StubAnswerer()
        else:
            det, ans = pipeline.default_detector(), pipeline.default_answerer()
        rec = _FirstText(ans)
        res = await pipeline.replay_fixture(fx, det, rec, speed=args.speed)
        r, d, a = grade_fixture(fx, res, rec.first_ms, stub, get)
        rows += r
        detections += d
        answers += a
        errors += [f"{fx.id}: {e}" for e in res.errors]
    if judge:
        print(f"judging {sum(map(needs_judge, rows))} answers ...", flush=True)
        await judge_rows(rows, judge)
    apply_verdicts(rows)
    if not stub and db.exists():
        # ponytail: re-runs retrieval for failures instead of recording what the answer saw;
        # same result while search is deterministic. Record hits in Timings/Answer if a
        # reranker or cache makes it nondeterministic.
        for r in rows:
            if r["verdict"] is False:  # the index connection lives on the search thread
                hits = await pipeline.search(r["detected_question"] or r["question"])
                r["retrieved"] = [(h["uri"], h["score"]) for h in hits]

    usage = dict(llm_anthropic.USAGE)
    if judge:
        for k, v in judge.usage.items():
            usage[judge.model, k] = usage.get((judge.model, k), 0) + v
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    reviewed = [r for r in rows if r["reviewed"]]
    reviewed_qids = {(r["fixture"], r["qid"]) for r in reviewed}
    m_all = metrics(rows, detections, answers, get is not None)
    m_rev = metrics(reviewed, detections, answers, get is not None)
    # Run-wide metrics are the same in both columns (see the report note).
    from wingline.providers.llm_anthropic import DEFAULT_MODELS

    meta = {
        "run_id": run_id,
        "git_sha": git_sha(),
        "stub": stub,
        "speed": args.speed,
        "fixtures": [p.stem for p in paths],
        "questions": len(rows),
        "reviewed_questions": len(reviewed_qids),
        "answer_model": "stub"
        if stub
        else os.environ.get("WINGLINE_LLM_ANSWER_MODEL", DEFAULT_MODELS["answer"]),
        "detect_model": "stub"
        if stub
        else os.environ.get("WINGLINE_LLM_DETECT_MODEL", DEFAULT_MODELS["detect"]),
        "judge_model": judge.model if judge else "none",
        "index": index_info(db),
        "wall_s": time.perf_counter() - t0,
        "usage": {f"{m}:{k}": v for (m, k), v in usage.items()},
        "cost": cost_line(usage),
        # Retrieval embeds on the CPU, so a busy machine inflates retrieve_ms.
        "load_avg": [round(x, 1) for x in os.getloadavg()] if hasattr(os, "getloadavg") else None,
        "latency_method": "timings+hold, +600 ms STT for the gate (D23)",
    }
    results = {
        "meta": meta,
        "all": m_all,
        "reviewed": m_rev,
        "gate": gate(m_rev) if reviewed else None,
        "questions": rows,
        "detections": detections,
        "answers": answers,
        "errors": errors,
    }
    out = args.out / run_id
    for n in range(1, 100):  # two runs in one second (tests) get their own folders
        if not out.exists():
            break
        out = args.out / f"{run_id}-{n}"
    prev = (
        None
        if args.compare == "none"
        else (Path(args.compare) if args.compare else previous_run(args.out, meta))
    )
    if prev:
        results["compare_to"] = str(prev)
        results["compare"] = compare(results, json.loads(prev.read_text(encoding="utf-8")))
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    (out / "report.md").write_text(report(results), encoding="utf-8")
    print(f"wrote {out / 'report.md'}")
    for key, label, *_ in METRICS:
        print(f"  {label}: {fmt(key, m_all[key])}")
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="eval", description=__doc__.split("\n")[0])
    ap.add_argument("--fixtures", nargs="+", help="fixture ids or paths (default: all calls)")
    ap.add_argument("--smoke", action="store_true", help=f"only {SMOKE[0]}; stubs without an LLM")
    ap.add_argument("--stub", action="store_true", help="stub detector and answerer, no judge")
    ap.add_argument(
        "--speed",
        choices=["fast", "realtime"],
        default="fast",
        help="replay speed (latency is from Timings either way, D23)",
    )
    ap.add_argument("--model", help="answer model (sets WINGLINE_LLM_ANSWER_MODEL)")
    ap.add_argument("--judge-model", default=grade.JUDGE_MODEL)
    ap.add_argument("--out", type=Path, default=REPORTS, help="reports directory")
    ap.add_argument(
        "--compare",
        help="results.json to compare with (default: latest earlier "
        "run over the same fixtures; 'none' to skip)",
    )
    asyncio.run(run(ap.parse_args(argv)))


if __name__ == "__main__":
    main()
