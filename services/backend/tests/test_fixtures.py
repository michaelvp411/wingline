# SPDX-License-Identifier: AGPL-3.0-or-later
"""Eval fixtures (eval/fixtures/*.json, TEST_PLAN §3): shape always, evidence against the
pinned corpus when it's fetched (it isn't in CI). Mirrors the checks in the pipeline
branch's Pydantic `Fixture` model without depending on it."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "seed" / "corpus" / "coder"
SEED_LOCK = (ROOT / "seed" / "SEED_LOCK").read_text(encoding="utf-8")
FIXTURES = sorted((ROOT / "eval" / "fixtures").glob("*.json"))
CATEGORIES = {"answerable", "unanswerable", "false_premise", "conflict"}
REPO_URI = re.compile(r"^repo://coder@([0-9a-f]{40})/(.+)#L(\d+)-L(\d+)$")
DOC_URI = re.compile(r"^doc://coder-docs/([^#]+)(#[a-z0-9_-]+)?$")


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def heading_slugs(doc):
    heads = re.findall(r"^#+\s+(.+?)\s*$", doc.read_text(encoding="utf-8"), re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}


def evidence(f):
    return [e for q in f["questions"] for e in q.get("evidence", [])]


def test_fixtures_exist():
    assert FIXTURES


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_shape(path):
    f = load(path)
    assert f["id"] == path.stem
    assert f["seed_lock"] in SEED_LOCK
    ev = f["events"]
    ts = [e["t"] for e in ev]
    assert ts == sorted(ts), "event times must not decrease"
    for e in ev:
        assert e["speaker"] in {"me", "them"} and e["text"].strip()
        assert isinstance(e.get("is_final", True), bool)

    qids = [q["qid"] for q in f["questions"]]
    assert len(qids) == len(set(qids)), "duplicate qid"
    labels = f["labels"]["question_events"]
    assert sorted(lab["qid"] for lab in labels) == sorted(qids), "labels and questions differ"
    for lab in labels:
        e = ev[lab["event_index"]]  # IndexError if out of range
        assert e["speaker"] == "them" and e.get("is_final", True), lab
    q_idx = {lab["event_index"] for lab in labels}
    for i in f["labels"]["non_question_events"]:
        assert 0 <= i < len(ev) and i not in q_idx, i
        # Labels cover only final "them" lines: the detector ignores "me" lines and partials.
        assert ev[i]["speaker"] == "them" and ev[i].get("is_final", True), i

    for q in f["questions"]:
        assert q["category"] in CATEGORIES, q["qid"]
        assert q["standalone_question"].strip(), q["qid"]
        assert q["reviewed"] is False or isinstance(q["reviewed"], bool)
        # Ground-truth fixtures (call-*) must cite evidence for everything but unanswerable.
        if f["id"].startswith("call-"):
            has_ev = bool(q["evidence"])
            assert has_ev == (q["category"] != "unanswerable"), q["qid"]
            assert bool(q["must_include"]) == has_ev, q["qid"]
            assert len(q["must_include"]) <= 3, q["qid"]  # atomic facts (TEST_PLAN §3)
            assert q["notes"].strip(), q["qid"]
    for uri in evidence(f):
        assert REPO_URI.match(uri) or DOC_URI.match(uri), uri


@pytest.mark.skipif(not CORPUS.is_dir(), reason="seed corpus not fetched (npm run seed)")
@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_evidence_in_corpus(path):
    f = load(path)
    for uri in evidence(f):
        if m := REPO_URI.match(uri):
            sha, rel, a, b = m[1], m[2], int(m[3]), int(m[4])
            assert sha == f["seed_lock"], uri
            lines = (CORPUS / rel).read_text(encoding="utf-8").splitlines()
            assert 1 <= a <= b <= len(lines), f"{uri}: file has {len(lines)} lines"
            assert any(line.strip() for line in lines[a - 1 : b]), f"{uri} is blank"
        else:
            m = DOC_URI.match(uri)
            doc = CORPUS / "docs" / m[1]
            assert doc.is_file(), uri
            if m[2]:  # the anchor must be one of the doc's headings, slugged
                assert m[2][1:] in heading_slugs(doc), uri
