# SPDX-License-Identifier: AGPL-3.0-or-later
"""S1 question set (eval/spikes/s1_questions.json): shape always, evidence ranges
against the pinned corpus when it's fetched (it isn't in CI)."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "seed" / "corpus" / "coder"
QUESTIONS = json.loads((ROOT / "eval/spikes/s1_questions.json").read_text(encoding="utf-8"))[
    "questions"
]
SCENARIOS = {"identity", "deployment", "templates", "connectivity", "security"}


def test_shape():
    assert len(QUESTIONS) == 20
    assert len({q["qid"] for q in QUESTIONS}) == 20
    assert {q["scenario"] for q in QUESTIONS} == SCENARIOS
    for q in QUESTIONS:
        assert q["question"].strip()
        assert 1 <= len(q["evidence"]) <= 3, q["qid"]
        for e in q["evidence"]:
            assert 1 <= e["start_line"] <= e["end_line"], q["qid"]
            assert e["why"].strip(), q["qid"]


@pytest.mark.skipif(not CORPUS.is_dir(), reason="seed corpus not fetched (npm run seed)")
@pytest.mark.parametrize("q", QUESTIONS, ids=[q["qid"] for q in QUESTIONS])
def test_evidence_in_corpus(q):
    for e in q["evidence"]:
        lines = (CORPUS / e["path"]).read_text(encoding="utf-8").splitlines()
        assert e["end_line"] <= len(lines), f"{e['path']} has {len(lines)} lines"
        span = lines[e["start_line"] - 1 : e["end_line"]]
        assert any(line.strip() for line in span), f"{e['path']}:{e['start_line']} is blank"
