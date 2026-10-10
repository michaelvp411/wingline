# SPDX-License-Identifier: AGPL-3.0-or-later
"""Question detection (PRD F3, SPEC §4, decision D20).

Stage 1 is a free regex gate on final "them" utterances. Stage 2 is one short call to the
detect-role LLM over the last few labeled utterances: it classifies the question and
rewrites it standalone, resolving "it"/"that" from context, in a two-line tagged reply.
"me" lines are context only, and partials are ignored.

An utterance that ends mid-clause is held. If no further "them" final arrives within
`silence_s` of stream time (event timestamps, never the wall clock, so fast replay
behaves like live), stage 2 runs on it. A "them" final inside that window continues it.
`tick(now)` and `flush()` let a caller advance stream time or end the call explicitly.

`gate(text)` is public so the pipeline can start retrieval on the raw stage-1 text while
stage 2 is still running (SPEC §7 "prefetch on partial questions").
"""

import math
import re
from collections import deque

from wingline.contracts import Detection, TranscriptEvent
from wingline.providers import LLM, provider

SYSTEM = """\
You watch a live sales call transcript between a sales engineer (me) and a prospect \
(them). Look at the last "them" line(s). Reply with exactly two lines:
KIND: technical_question, buying_signal, or other
QUESTION: the question rewritten as one standalone question (replace "it", "that", \
"they" with what they refer to), or empty if KIND is other
technical_question: asks how the product works, what it supports, or how to deploy, \
configure, secure, or integrate it, even if phrased as a statement or buried in one.
buying_signal: asks about pricing, licensing, seats, trials, contracts, or timelines.
other: small talk, audio checks, rhetorical or social questions, or no question."""

MAX_TOKENS = 80  # replies run ~35 tokens (D18); headroom so a long question isn't cut off

_PHRASES = re.compile(
    r"\b("
    r"(does|do|did|can|could|would|will|is|are|was|were|has|have|should|shall)\s+"
    r"(it|you|your|that|this|they|there|we|i|the|its)"
    r"|how\s+(do|does|did|would|will|can|could|is|are|much|many|long)"
    r"|what\s+(happens|if|about|is|are|does|do|would|kind|sort|type)"
    r"|(why|when|where|which|who)\s+(do|does|is|are|would|can|should)"
    r"|is\s+there\s+(a|any)|any\s+way|whether|wondering|curious|tell\s+me|walk\s+me\s+through"
    r"|(want|wants|need|needs|'d\s+like)\s+to\s+(know|understand)|know\s+if"
    r"|pricing|price|cost|licens\w*|per\s+seat|trial|contract"
    r")\b",
    re.IGNORECASE,
)
_DANGLING = {
    "and", "or", "but", "so", "because", "if", "the", "a", "an", "to", "of", "with", "for",
    "like", "um", "uh", "is", "are", "does", "do", "can", "that", "which", "about", "when",
}  # fmt: skip


def gate(text: str) -> bool:
    """Stage 1: could this utterance hold a question? Cheap and recall-first."""
    return "?" in text or bool(_PHRASES.search(text))


def unfinished(text: str) -> bool:
    """Ends mid-clause: no closing . ? !, a trailing '...', or a dangling word before '.'."""
    t = text.strip()
    words = re.findall(r"[a-z']+", t.lower())
    dangling = t.endswith(".") and bool(words) and words[-1] in _DANGLING
    return not t or t[-1] not in ".?!" or t.endswith("...") or dangling


def parse_reply(reply: str) -> tuple[str, str]:
    """'KIND: x\\nQUESTION: y' -> (kind, question); anything unparseable is ('other', '')."""
    kind, question = "other", ""
    for line in reply.splitlines():
        tag, sep, value = line.strip().lstrip("-*# ").replace("**", "").partition(":")
        tag = tag.strip().upper()
        if sep and tag == "KIND":
            kind = value.strip().lower()
        elif sep and tag == "QUESTION":
            question = value.strip()
    if kind not in ("technical_question", "buying_signal") or not question:
        return "other", ""
    return kind, question


class Detector:
    """Conforms to pipeline.Detector (#16): `await detect(event)` with every final event,
    in order, one call at a time. The pipeline times each call as detect_ms."""

    def __init__(self, llm: LLM | None = None, *, window: int = 6, silence_s: float = 1.2):
        self.llm = llm or provider("llm", role="detect")
        self.silence_s = silence_s
        self.history: deque[TranscriptEvent] = deque(maxlen=window)
        self.pending: list[TranscriptEvent] = []  # an unfinished "them" turn, held
        # ponytail: a held turn fires only when detect()/tick() sees stream time pass, or
        # at flush(). The pipeline (#16) has no end-of-call or idle hook yet, so a call
        # that ends on an unfinished question drops it, and live mode will need the
        # pipeline to tick() on its STT clock when the line goes quiet.

    async def detect(self, event: TranscriptEvent) -> list[Detection]:
        if not event.is_final:
            return []
        out = await self.tick(event.t_start)
        self.history.append(event)
        if event.speaker != "them":
            return out
        self.pending.append(event)
        text = " ".join(e.text for e in self.pending)
        if unfinished(text):
            return out
        turn, self.pending = self.pending, []
        if gate(text) and (d := await self._stage2(turn, event.t_end)):
            out.append(d)
        return out

    async def tick(self, now: float) -> list[Detection]:
        """Stream time is `now`: run stage 2 on a held turn once its silence has passed."""
        if not self.pending or now - self.pending[-1].t_end < self.silence_s:
            return []
        turn, self.pending = self.pending, []
        d = await self._stage2(turn, turn[-1].t_end + self.silence_s)
        return [d] if d else []

    async def flush(self) -> list[Detection]:
        """End of call: a held turn counts as followed by silence."""
        return await self.tick(math.inf)

    async def _stage2(self, turn: list[TranscriptEvent], at: float) -> Detection | None:
        prompt = "\n".join(f"{e.speaker}: {e.text}" for e in self.history)
        reply = "".join([p async for p in self.llm.stream(
            system=SYSTEM, prompt=prompt, max_tokens=MAX_TOKENS
        )])  # fmt: skip
        kind, question = parse_reply(reply)
        if kind == "other":
            return None
        return Detection(
            id=f"det-{turn[-1].id}",
            trigger_event_ids=[e.id for e in turn],
            kind=kind,
            question_text=question,
            detected_at=at,
        )
