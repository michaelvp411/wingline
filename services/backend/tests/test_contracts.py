# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from wingline.contracts import MODELS, Answer

ROOT = Path(__file__).resolve().parents[3]
FIX = "run `npm run schema`, then update apps/desktop/src/contracts.ts to match"


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_schema_snapshot_current(model) -> None:
    committed = json.loads((ROOT / "schema" / f"{model.__name__}.json").read_text("utf-8"))
    assert committed == model.model_json_schema(), FIX


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_ts_fields_match(model) -> None:
    ts = (ROOT / "apps/desktop/src/contracts.ts").read_text("utf-8")
    body = re.search(rf"export interface {model.__name__} \{{(.*?)\n\}}", ts, re.S)
    assert body, f"{model.__name__} missing from contracts.ts"
    ts_fields = set(re.findall(r"^\s+(\w+)\??:", body.group(1), re.M))
    assert ts_fields == set(model.model_fields), FIX


def _answer(**kw) -> dict:
    t = dict(detect_ms=1, retrieve_ms=1, llm_first_token_ms=1, llm_total_ms=1, total_ms=1)
    base = dict(
        detection_id="d1",
        status="answered",
        headline="Yes, via OIDC.",
        bullets=[],
        citations=[{"chunk_id": "c1", "uri": "doc://coder/admin/auth.md#OIDC"}],
        confidence="high",
        timings=t,
    )
    return base | kw


def test_answer_valid() -> None:
    Answer.model_validate(_answer())


@pytest.mark.parametrize(
    "bad",
    [
        {"citations": []},  # answered without citation
        {"bullets": ["a", "b", "c", "d"]},
        {"headline": "one\ntwo\nthree"},
        {"confidence": "certain"},
    ],
)
def test_answer_invariants(bad) -> None:
    with pytest.raises(ValidationError):
        Answer.model_validate(_answer(**bad))


def test_abstained_needs_no_citation() -> None:
    Answer.model_validate(_answer(status="abstained", citations=[], confidence="low"))
