# SPDX-License-Identifier: AGPL-3.0-or-later
"""Eval graders and harness (#19). No network: the judge is faked, the index is a temp
SQLite file, and the end-to-end run uses the stub detector and answerer."""

import asyncio
import json
import sqlite3

import pytest

from wingline import evaluate, grade
from wingline.contracts import Answer, Citation, Timings

REPO = "repo://coder@abc/coderd/x.go"
DOC = "doc://coder-docs/admin/a.md"
T = Timings(detect_ms=1, retrieve_ms=1, llm_first_token_ms=1, llm_total_ms=1, total_ms=4)


def ans(status="answered", cites=(), headline="h", bullets=()) -> Answer:
    cs = list(cites) or ([] if status == "abstained" else [Citation(chunk_id="c1", uri="u")])
    return Answer(
        detection_id="d", status=status, headline=headline, bullets=list(bullets),
        citations=cs, confidence="medium", timings=T,
    )  # fmt: skip


@pytest.fixture
def index(tmp_path):
    p = tmp_path / "i.db"
    db = sqlite3.connect(p)
    db.execute("CREATE TABLE chunks (id TEXT, uri TEXT, text TEXT)")
    db.execute(
        "INSERT INTO chunks VALUES ('c1', ?, ?)", (f"{REPO}#L1-L5", "// Retention is\n// 0 days.")
    )
    db.commit()
    db.close()
    return grade.chunk_lookup(p)


def test_citation_validity(index) -> None:
    ok = Citation(chunk_id="c1", uri=f"{REPO}#L1-L5", quote="Retention is 0 days.")
    assert grade.check_citation(ok, index) is None
    no_quote = Citation(chunk_id="c1", uri=f"{REPO}#L1-L5")  # abstention sources carry none
    assert grade.check_citation(no_quote, index) is None
    assert grade.check_citation(ok.model_copy(update={"chunk_id": "zz"}), index) == (
        "chunk id not in index"
    )
    assert grade.check_citation(ok.model_copy(update={"uri": DOC}), index) == (
        "uri does not match chunk"
    )
    bad = ok.model_copy(update={"quote": "Retention is 90 days."})
    assert grade.check_citation(bad, index) == "quote not in chunk"


def test_no_index_means_not_measured(tmp_path) -> None:
    assert grade.chunk_lookup(tmp_path / "missing.db") is None


def test_cites_evidence() -> None:
    assert grade.cites_evidence(f"{REPO}#L10-L20", f"{REPO}#L18-L30")
    assert not grade.cites_evidence(f"{REPO}#L10-L20", f"{REPO}#L21-L30")
    assert not grade.cites_evidence("repo://coder@abc/other.go#L1-L9", f"{REPO}#L1-L9")
    assert grade.cites_evidence(f"{DOC}#scim", DOC)  # page-level evidence takes any anchor
    assert grade.cites_evidence(f"{DOC}#scim", f"{DOC}#scim")
    assert not grade.cites_evidence(f"{DOC}#scim", f"{DOC}#oidc")
    assert not grade.cites_evidence(f"{DOC}#scim", f"{REPO}#L1-L9")


def test_cites_two_sides() -> None:
    ev = [f"{DOC}#a", f"{REPO}#L1-L9"]
    assert grade.cites_two_sides([f"{DOC}#a", f"{REPO}#L5-L6"], ev)
    assert not grade.cites_two_sides([f"{DOC}#a"], ev)
    # Two citations of the same side don't count, even if a page-level entry also matches.
    assert not grade.cites_two_sides([f"{DOC}#a", f"{DOC}#a"], [DOC, f"{DOC}#a", f"{REPO}#L1-L9"])


def V(cat, a, valid=(), present=None, claimed=None, evidence=()):
    return grade.verdict(cat, a, list(valid), present, claimed, list(evidence))


def test_verdicts() -> None:
    c = Citation(chunk_id="c1", uri="u", quote="q")
    assert V("answerable", None).why == "not detected"
    assert V("answerable", ans(), [c], [True, True], [False]).passed
    assert V("answerable", ans(), [c], [True, False], [False]).why == "1/2 facts present"
    assert V("answerable", ans(), [c], [True], [True]).why == "makes a forbidden claim"
    assert V("answerable", ans(), [], [True], []).why == "no valid citation"
    assert not V("answerable", ans("abstained")).passed
    assert V("answerable", ans()) is None  # needed the judge, judge didn't run
    assert V("unanswerable", ans("abstained")).passed
    assert not V("unanswerable", ans()).passed
    assert V("false_premise", ans("abstained")).passed
    assert V("false_premise", ans(), [c], [False, True], [False]).passed
    assert not V("false_premise", ans(), [c], [False, False], [False]).passed
    assert not V("false_premise", ans(), [c], [True], [True]).passed
    two = [
        Citation(chunk_id="a", uri=f"{DOC}#a", quote="q"),
        Citation(chunk_id="b", uri=f"{REPO}#L2-L2", quote="q"),
    ]
    assert V("conflict", ans(), two, evidence=[f"{DOC}#a", f"{REPO}#L1-L9"]).passed
    assert not V("conflict", ans(), two[:1], evidence=[f"{DOC}#a", f"{REPO}#L1-L9"]).passed


def test_judge_prompt_and_parse() -> None:
    a = ans(
        headline="Use X.",
        bullets=["Y is Premium."],
        cites=[Citation(chunk_id="c", uri="u", quote="SECRET CORPUS")],
    )
    p = grade.judge_prompt("Q?", a, ["X", "Y"], ["Z"])
    assert "Use X." in p and "- Y is Premium." in p and "1. Y" in p
    assert "SECRET CORPUS" not in p  # the judge never sees corpus text
    reply = json.dumps({
        "facts": [{"index": 1, "present": False, "answer_span": ""},
                  {"index": 0, "present": True, "answer_span": "Use X."}],
        "claims": [{"index": 0, "claimed": False, "answer_span": ""}],
    })  # fmt: skip
    assert grade.parse_judgment(reply, 2, 1) == ([True, False], [False])
    with pytest.raises(ValueError):
        grade.parse_judgment(reply, 3, 1)
    assert grade.judge_schema()["additionalProperties"] is False


def test_pct_and_gate() -> None:
    assert evaluate.pct([], 0.5) is None
    assert evaluate.pct([3, 1, 2], 0.5) == 2
    assert evaluate.pct(list(range(1, 21)), 0.95) == 19
    m = {k: {"value": None} for k, *_ in evaluate.METRICS}
    assert evaluate.gate(m) is None
    m.update(
        answer_accuracy={"value": 0.9}, fabricated_citations={"value": 0},
        abstention={"value": 0.9}, first_text_p50_s={"value": 2.0}, complete_p95_s={"value": 5.0},
    )  # fmt: skip
    assert evaluate.gate(m) is True
    m["fabricated_citations"] = {"value": 1}
    assert evaluate.gate(m) is False


def test_compare_flags_regressions() -> None:
    def res(acc, fab, lat):
        return {"all": {"answer_accuracy": {"value": acc}, "fabricated_citations": {"value": fab},
                        "complete_p95_s": {"value": lat}}}  # fmt: skip

    cur = {"all": {k: {"value": None} for k, *_ in evaluate.METRICS} | res(0.80, 1, 6.0)["all"]}
    rows = {r["metric"]: r for r in evaluate.compare(cur, res(0.84, 0, 4.0))}
    assert rows["Answer accuracy"]["regression"]  # -4 points
    assert rows["Fabricated citations"]["regression"]
    assert not rows["Latency, complete p95 (+0.6 s STT)"]["regression"]
    rows = {r["metric"]: r for r in evaluate.compare(cur, res(0.82, 1, 6.0))}
    assert not rows["Answer accuracy"]["regression"]  # -2 points is within tolerance


class FakeJudge:
    model = "fake"
    usage = {"input": 0, "output": 0}

    def __init__(self, fail=False):
        self.fail = fail

    async def __call__(self, question, a, facts, claims):
        if self.fail:
            raise ValueError("boom")
        return [True] * len(facts), [False] * len(claims), "{}"


def test_judge_rows_records_errors() -> None:
    row = {"question": "Q", "answer": ans().model_dump(), "must_include": ["f"],
           "must_not_claim": [], "present": None, "claimed": None, "judge_raw": None,
           "judge_error": None}  # fmt: skip
    asyncio.run(evaluate.judge_rows([row], FakeJudge()))
    assert row["present"] == [True] and row["claimed"] == []
    row2 = dict(row, present=None, claimed=None)
    asyncio.run(evaluate.judge_rows([row2], FakeJudge(fail=True)))
    assert row2["present"] is None and "boom" in row2["judge_error"]


def test_stub_smoke_end_to_end(tmp_path, monkeypatch) -> None:
    """What `npm run eval-smoke` does in CI: no key, no index, stubs, real report."""
    monkeypatch.setenv("WINGLINE_DB", str(tmp_path / "missing.db"))
    monkeypatch.setenv("WINGLINE_LLM", "stub")
    monkeypatch.setattr(evaluate, "load_env", lambda: None)
    evaluate.main(["--smoke", "--out", str(tmp_path / "r")])
    (run,) = (tmp_path / "r").iterdir()
    results = json.loads((run / "results.json").read_text(encoding="utf-8"))
    assert results["meta"]["stub"] and results["meta"]["fixtures"] == ["call-01-identity"]
    assert results["gate"] is None  # nothing is reviewed yet
    assert {k for k, *_ in evaluate.METRICS} <= set(results["all"])
    text = (run / "report.md").read_text(encoding="utf-8")
    assert "STUB RUN" in text and "not evaluable" in text
    assert "Fabricated citations | <= 0 | not measured (no index)" in text
    # A second run compares with the first.
    evaluate.main(["--smoke", "--out", str(tmp_path / "r")])
    latest = max((tmp_path / "r").iterdir())
    assert "## Compared with" in (latest / "report.md").read_text(encoding="utf-8")


def test_full_eval_refuses_stub_llm(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("WINGLINE_LLM", "stub")
    monkeypatch.setattr(evaluate, "load_env", lambda: None)
    with pytest.raises(SystemExit):
        evaluate.main(["--out", str(tmp_path)])
