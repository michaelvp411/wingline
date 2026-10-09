# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared data contracts (SPEC §3). Source of truth for schema/*.json and the TS types.

Run `npm run schema` after changing a model, then update apps/desktop/src/contracts.ts.
"""

import json
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class TranscriptEvent(BaseModel):
    id: str  # stable per utterance revision chain
    t_start: float  # seconds from call start
    t_end: float
    speaker: str  # v1 uses "me" and "them"
    text: str
    is_final: bool  # partials are replaced by finals
    source: Literal["live", "replay"]


class Detection(BaseModel):
    id: str
    trigger_event_ids: list[str]  # final utterances that formed the question
    kind: Literal["technical_question", "buying_signal", "other"]
    question_text: str  # cleaned, standalone form of the question
    detected_at: float


class Citation(BaseModel):
    chunk_id: str
    uri: str  # repo://<name>@<sha>/<path>#L<a>-L<b>  or  doc://<source>/<path>#<heading>
    quote: str | None = None  # short exact excerpt from the chunk, verified


class Timings(BaseModel):
    stt_final_ms: float | None = None  # live mode only
    detect_ms: float
    retrieve_ms: float
    llm_first_token_ms: float
    llm_total_ms: float
    total_ms: float


class Answer(BaseModel):
    detection_id: str
    status: Literal["answered", "abstained"]
    headline: str  # max 2 lines
    bullets: list[str] = Field(max_length=3)
    citations: list[Citation]
    confidence: Literal["high", "medium", "low"]
    follow_up_question: str | None = None
    timings: Timings

    @model_validator(mode="after")
    def _check(self) -> "Answer":
        if len(self.headline.splitlines()) > 2:
            raise ValueError("headline is at most 2 lines")
        if self.status == "answered" and not self.citations:
            raise ValueError("an answered Answer needs at least one citation")
        return self


MODELS = [TranscriptEvent, Detection, Citation, Timings, Answer]


def export(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for m in MODELS:
        text = json.dumps(m.model_json_schema(), indent=2) + "\n"
        (out_dir / f"{m.__name__}.json").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    export(Path(sys.argv[1]))
