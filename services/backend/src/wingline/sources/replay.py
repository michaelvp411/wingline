# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixture files (TEST_PLAN §3) and ReplaySource (SPEC §9, PRD F9)."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from wingline.contracts import TranscriptEvent


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a typo in ground truth fails loudly


class FixtureEvent(_Strict):
    t: float  # seconds from call start at which the utterance (or partial) is emitted
    speaker: str
    text: str
    is_final: bool = True


class QuestionLabel(_Strict):
    event_index: int
    qid: str


class Labels(_Strict):
    question_events: list[QuestionLabel] = []
    non_question_events: list[int] = []


class Question(_Strict):
    qid: str
    category: Literal["answerable", "unanswerable", "false_premise", "conflict"]
    standalone_question: str
    must_include: list[str] = []
    must_not_claim: list[str] = []
    evidence: list[str] = []
    notes: str = ""
    reviewed: bool = False  # only reviewed questions count toward the gate (TEST_PLAN §3)


class Fixture(_Strict):
    id: str
    title: str
    seed_lock: str
    events: list[FixtureEvent]
    labels: Labels = Labels()
    questions: list[Question] = []

    @model_validator(mode="after")
    def _check(self) -> "Fixture":
        ts = [e.t for e in self.events]
        if ts != sorted(ts):
            raise ValueError("event times must not decrease")
        qids = {q.qid for q in self.questions}
        n = len(self.events)
        for lab in self.labels.question_events:
            if lab.qid not in qids:
                raise ValueError(f"bad question label {lab}")
        labeled = [lab.event_index for lab in self.labels.question_events]
        for i in labeled + self.labels.non_question_events:
            if not 0 <= i < n:
                raise ValueError(f"label index {i} out of range")
            e = self.events[i]
            if e.speaker != "them" or not e.is_final:  # the label convention (#18)
                raise ValueError(f"label index {i}: only final 'them' events are labeled")
        for q in self.questions:
            if q.reviewed and q.category == "answerable" and not q.evidence:
                raise ValueError(f"{q.qid}: a reviewed answerable question needs evidence")
        return self

    @classmethod
    def load(cls, path: Path | str) -> "Fixture":
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))


class ReplaySource:
    """Emits a fixture's events as TranscriptEvents, at their recorded times or at once.

    Ids are "<fixture id>:<i>", where i is the index of the first event of the utterance:
    a partial and the events up to the same speaker's next final share one id. With an
    all-final fixture, event i has id "<fixture id>:<i>". t_start = t_end = the event's t
    (the format records one time per event).
    """

    def __init__(self, fixture: Fixture, speed: Literal["realtime", "fast"] = "fast") -> None:
        self.fixture = fixture
        self.speed = speed

    async def events(self) -> AsyncIterator[TranscriptEvent]:
        loop = asyncio.get_running_loop()
        start = loop.time()
        open_ids: dict[str, str] = {}  # speaker -> id of their unfinished utterance
        for i, e in enumerate(self.fixture.events):
            # Sleep to an absolute schedule so delays don't accumulate; fast mode still
            # yields to the loop so answers interleave and stop is prompt.
            wait = start + e.t - loop.time() if self.speed == "realtime" else 0
            await asyncio.sleep(max(0.0, wait))
            eid = open_ids.setdefault(e.speaker, f"{self.fixture.id}:{i}")
            if e.is_final:
                del open_ids[e.speaker]
            yield TranscriptEvent(
                id=eid,
                t_start=e.t,
                t_end=e.t,
                speaker=e.speaker,
                text=e.text,
                is_final=e.is_final,
                source="replay",
            )
