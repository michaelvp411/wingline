# SPDX-License-Identifier: AGPL-3.0-or-later
"""Source -> detector -> answerer, shared by the API and the eval harness (SPEC §1, §9).

The detector (#14) and answerer (#15) plug in through the two protocols below.
StubDetector and StubAnswerer need no LLM or index; tests use them.

Every message is a dict handed to `emit`, the same shapes the WebSocket sends:
  {"type": "transcript", "event": TranscriptEvent}
  {"type": "detection", "detection": Detection}
  {"type": "answer", "answer": Answer, "final": bool}
  {"type": "error", "message": str}
Values are Pydantic models; the WebSocket layer serializes them.
"""

import asyncio
import logging
import os
import time
import uuid
from collections.abc import AsyncIterator, Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from wingline.contracts import Answer, Citation, Detection, Timings, TranscriptEvent
from wingline.providers import TranscriptSource

log = logging.getLogger(__name__)

Emit = Callable[[dict], None]


class Detector(Protocol):
    async def detect(self, event: TranscriptEvent) -> list[Detection]:
        """Called with every final TranscriptEvent, in order, one call at a time.

        Keep any context window as instance state. Return [] when nothing is detected.
        The pipeline times this call and reports it as detect_ms.
        """
        ...


class Answerer(Protocol):
    def answer(
        self, detection: Detection, detect_ms: float = 0.0
    ) -> AsyncIterator[tuple[Answer, bool]]:
        """Yield (answer, final): any partials with final=False, then one with final=True.

        detect_ms is measured by the pipeline (0 for /ask). Report it in Timings and make
        total_ms = detect_ms + this call's wall time. Several answer() calls can run at
        once (a new question doesn't wait). Matches AnswerService in #37.
        """
        ...


class StubDetector:
    """Any final "them" utterance ending in "?" is a technical question, verbatim."""

    async def detect(self, event: TranscriptEvent) -> list[Detection]:
        if event.speaker != "them" or not event.text.rstrip().endswith("?"):
            return []
        return [
            Detection(
                id=f"det-{uuid.uuid4().hex[:12]}",
                trigger_event_ids=[event.id],
                kind="technical_question",
                question_text=event.text.strip(),
                detected_at=time.time(),
            )
        ]


def index_path() -> Path:
    from wingline.retrieval import DEFAULT_DB

    return Path(os.environ.get("WINGLINE_DB", DEFAULT_DB))


async def search(question: str) -> list[dict]:
    from wingline.retrieval import in_search_thread
    from wingline.retrieval import search as _search

    return await in_search_thread(_search, question)


def warm_up() -> Future:
    """Load the index and embedding model in the background (the first search takes
    seconds, D17), so the first question doesn't pay for it. Returns at once; await the future to
    wait for it."""

    def warm() -> None:
        from wingline.retrieval import search as _search

        try:
            _search("warm up")
        except Exception:
            log.exception("index warm-up failed")

    from wingline.retrieval import search_thread

    return search_thread.submit(warm)


class StubAnswerer:
    """Always abstains. Lists the closest retrieved chunks when an index exists."""

    async def answer(
        self, detection: Detection, detect_ms: float = 0.0
    ) -> AsyncIterator[tuple[Answer, bool]]:
        t0 = time.perf_counter()
        hits, retrieve_ms = [], 0.0
        if index_path().exists():
            hits = await search(detection.question_text)
            retrieve_ms = (time.perf_counter() - t0) * 1000
        headline = "Stub answerer: no answer generated. Verify with engineering."
        # Headline first (SPEC §6), then the full card.
        partial = dict(
            detection_id=detection.id,
            status="abstained",
            headline=headline,
            bullets=[],
            citations=[],
            confidence="low",
        )
        zero = dict(
            detect_ms=detect_ms, retrieve_ms=retrieve_ms, llm_first_token_ms=0, llm_total_ms=0
        )
        ms = detect_ms + (time.perf_counter() - t0) * 1000
        yield Answer(**partial, timings=Timings(**zero, total_ms=ms)), False
        partial["citations"] = [Citation(chunk_id=h["id"], uri=h["uri"]) for h in hits[:3]]
        partial["bullets"] = ["Closest sources below." if hits else "No index found."]
        ms = detect_ms + (time.perf_counter() - t0) * 1000
        yield Answer(**partial, timings=Timings(**zero, total_ms=ms)), True


def default_detector() -> Detector:
    from wingline.detect import Detector

    return Detector()


def default_answerer() -> Answerer:
    from wingline.answer import AnswerService

    return AnswerService()


async def answer(
    answerer: Answerer,
    detection: Detection,
    detect_ms: float,
    emit: Emit,
    stt_final_ms: float | None = None,
) -> None:
    """Stream one detection's answers to `emit`. A live run passes the STT latency of the
    question's last utterance, which goes into every Answer's timings."""
    try:
        async for a, final in answerer.answer(detection, detect_ms):
            if stt_final_ms is not None:
                t = a.timings.model_copy(update={"stt_final_ms": stt_final_ms})
                a = a.model_copy(update={"timings": t})
            emit({"type": "answer", "answer": a, "final": final})
    except Exception as e:
        log.exception("answerer failed on %s", detection.id)
        emit({"type": "error", "message": f"answer failed for {detection.id}: {e}"})


async def run(source: TranscriptSource, detector: Detector, answerer: Answerer, emit: Emit) -> None:
    """Run a source to its end and wait for every answer. Cancel the task to stop.

    Transcript events go out as they arrive; detection runs in its own task so a slow
    detector doesn't hold up the transcript; each detection is answered in its own task.

    A live source also offers set_tick (it calls back with stream time when the line goes
    quiet, so the detector's tick() can release a held question) and stt_final_ms.
    """
    finals: asyncio.Queue[TranscriptEvent | float | None] = asyncio.Queue()
    stt_ms: dict[str, float] = getattr(source, "stt_final_ms", {})
    if set_tick := getattr(source, "set_tick", None):
        set_tick(finals.put_nowait)

    async with asyncio.TaskGroup() as tg:

        async def handle(call, what: str) -> None:
            t0 = time.perf_counter()
            try:
                found = await call
            except Exception as e:
                log.exception("detector failed on %s", what)
                emit({"type": "error", "message": f"detection failed on {what}: {e}"})
                return
            ms = (time.perf_counter() - t0) * 1000
            for d in found:
                emit({"type": "detection", "detection": d})
                stt = stt_ms.get(d.trigger_event_ids[-1]) if d.trigger_event_ids else None
                tg.create_task(answer(answerer, d, ms, emit, stt))

        async def detect_loop() -> None:
            while (ev := await finals.get()) is not None:
                if isinstance(ev, float):  # live: the "them" line went quiet at stream time ev
                    if tick := getattr(detector, "tick", None):
                        await handle(tick(ev), f"silence at {ev:.1f}s")
                    continue
                await handle(detector.detect(ev), ev.id)
            # A detector may hold an unfinished turn (#14); release it when the source ends.
            # On stop the whole run is cancelled, so there's nothing to flush into.
            if flush := getattr(detector, "flush", None):
                await handle(flush(), "flush at end of source")

        tg.create_task(detect_loop())
        async for ev in source.events():
            emit({"type": "transcript", "event": ev})
            if ev.is_final:
                finals.put_nowait(ev)
        finals.put_nowait(None)


def ask_detection(question: str) -> Detection:
    """A typed question (POST /ask) becomes a Detection with no trigger events."""
    return Detection(
        id=f"ask-{uuid.uuid4().hex[:12]}",
        trigger_event_ids=[],
        kind="technical_question",
        question_text=question.strip(),
        detected_at=time.time(),
    )


@dataclass
class ReplayResult:
    events: list[TranscriptEvent]  # events[i] came from fixture event i
    detections: list[Detection]
    answers: list[Answer]  # final answers only, in completion order
    first_text_ms: dict[str, float] = field(default_factory=dict)
    # Wall time per detection id from the emission of its last trigger event to the
    # first answer message with a headline (SPEC §6 "first visible text").
    errors: list[str] = field(default_factory=list)


async def replay_fixture(
    fixture,
    detector: Detector | None = None,
    answerer: Answerer | None = None,
    speed: Literal["fast", "realtime"] = "fast",
) -> ReplayResult:
    """Headless replay for the eval harness: same pipeline, no web server.

    `fixture` is a Fixture or a path to a fixture file.
    """
    from wingline.sources.replay import Fixture, ReplaySource

    if not isinstance(fixture, Fixture):
        fixture = Fixture.load(fixture)
    if index_path().exists():
        await asyncio.wrap_future(warm_up())  # cold load is startup cost, not answer latency
    out = ReplayResult([], [], [])
    sent_at: dict[str, float] = {}
    det_at: dict[str, float] = {}

    def emit(msg: dict) -> None:
        t = time.perf_counter()
        match msg["type"]:
            case "transcript":
                out.events.append(msg["event"])
                sent_at[msg["event"].id] = t
            case "detection":
                d = msg["detection"]
                out.detections.append(d)
                det_at[d.id] = max((sent_at[i] for i in d.trigger_event_ids), default=t)
            case "answer":
                a = msg["answer"]
                if a.headline and a.detection_id not in out.first_text_ms:
                    out.first_text_ms[a.detection_id] = (t - det_at[a.detection_id]) * 1000
                if msg["final"]:
                    out.answers.append(a)
            case "error":
                out.errors.append(msg["message"])

    await run(
        ReplaySource(fixture, speed=speed),
        detector or default_detector(),
        answerer or default_answerer(),
        emit,
    )
    return out
