# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answer service: evidence-only answers, a deterministic verifier, and abstention (SPEC §6).

retrieve -> prompt the LLM with the chunks -> stream tagged fields -> verify citations ->
score confidence -> answer or abstain. Rules and defaults are in docs/decisions.md D19.

Verifier rule: a citation survives only if its chunk id is one of the retrieved chunks and
its quote appears in that chunk's text after normalize(), applied to both:
1. line-leading markup is removed: blockquote `>`, comment `//` and `#`, and `*` (so a
   quote may run across a "> " or "// " line break, as models copy them);
2. runs of whitespace (spaces, tabs, newlines) collapse to one space; ends are stripped;
3. one pair of quote marks or backticks wrapping the whole quote is removed.
Nothing else: case, punctuation, and Unicode are compared exactly. A citation without a
quote fails (stricter than SPEC §6.3, which only checks quotes that are present). A chunk
cited twice counts once and keeps its first quote that verifies.
"""

import logging
import os
import re
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

from wingline.contracts import Answer, Citation, Detection, Timings
from wingline.providers import LLM, provider
from wingline.providers.llm_format import FORMAT_INSTRUCTIONS, fields, split_cite

log = logging.getLogger(__name__)

ABSTAIN_HEADLINE = "Not enough evidence. Verify with engineering"
MAX_TOKENS = 600  # S4: answers ran 300-400 output tokens (D18)
HEADLINE_MAX_CHARS = 240  # about two lines on the answer card (F7)
MAX_BULLETS = 3
MAX_CITES = 3
ABSTAIN_SOURCES = 3  # closest chunks shown with an abstention
EVIDENCE_POINTS = {"strong": 2, "partial": 1}  # weak, none, or missing: abstain

SYSTEM = f"""\
You help a sales engineer answer a customer's technical question live on a call.
Answer only from the chunks provided. Do not use outside knowledge.
If the question assumes something the chunks contradict, the HEADLINE corrects it.
If the chunks do not clearly answer the question, say so in the HEADLINE \
and use EVIDENCE: weak or none.
Never contradict a chunk. If chunks disagree, say so in the HEADLINE, \
add a CONFLICT line, and cite both.
Keep it short: the engineer reads it mid-call.

{FORMAT_INSTRUCTIONS}"""


def _env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclass(frozen=True)
class Thresholds:
    """Confidence points (0-4): evidence strong 2 / partial 1, +1 if the best valid cited
    chunk has an RRF score >= min_score, +1 if the verifier dropped no citation."""

    # RRF 0.025 ~ the chunk ranked high in both the vector and the keyword list; a chunk
    # found by one list alone scores <= 1/61 = 0.0164 (D17, D19).
    min_score: float = 0.025
    high: float = 4  # points for "high"
    medium: float = 3  # points for "medium"; below this is "low"
    abstain_below: float = 2  # fewer points than this abstains

    @classmethod
    def from_env(cls) -> "Thresholds":
        return cls(
            min_score=_env_float("WINGLINE_CONF_MIN_SCORE", cls.min_score),
            high=_env_float("WINGLINE_CONF_HIGH", cls.high),
            medium=_env_float("WINGLINE_CONF_MEDIUM", cls.medium),
            abstain_below=_env_float("WINGLINE_CONF_ABSTAIN_BELOW", cls.abstain_below),
        )


_QUOTES = {'"': '"', "'": "'", "`": "`", "“": "”", "‘": "’"}


_LINE_MARK = re.compile(r"^[ \t]*(?:(?:>|//+|#+|\*)[ \t]?)+", re.M)


def normalize(s: str) -> str:
    s = " ".join(_LINE_MARK.sub("", s).split())
    if len(s) >= 2 and _QUOTES.get(s[0]) == s[-1]:
        s = s[1:-1].strip()
    return s


def verify(cites: list[tuple[str, str | None]], chunks: list[dict]) -> list[Citation]:
    """Citations whose id was retrieved and whose quote is verbatim in that chunk (see the
    module docstring for the exact rule), one per chunk, in citation order."""
    by_id = {c["id"]: c for c in chunks}
    out: list[Citation] = []
    for chunk_id, quote in cites:
        c = by_id.get(chunk_id)
        if c is None or not quote or any(x.chunk_id == chunk_id for x in out):
            continue
        q = normalize(quote)
        if q and q in normalize(c["text"]):
            out.append(Citation(chunk_id=chunk_id, uri=c["uri"], quote=q))
    return out


def confidence(
    evidence: str | None, valid: list[Citation], n_cited: int, chunks: list[dict], t: Thresholds
) -> tuple[str, bool]:
    """(confidence, abstain). Hard abstain on no valid citation or weak/none evidence."""
    ev = EVIDENCE_POINTS.get((evidence or "").strip().lower())
    if ev is None or not valid:
        return "low", True
    score = {c["id"]: c["score"] for c in chunks}
    points = ev
    points += max(score[v.chunk_id] for v in valid) >= t.min_score
    points += len(valid) == n_cited
    if points < t.abstain_below:
        return "low", True
    return ("high" if points >= t.high else "medium" if points >= t.medium else "low"), False


def prompt(question: str, chunks: list[dict]) -> str:
    parts = []
    for c in chunks:
        where = c["symbol"] or " > ".join(c["heading_path"])
        attrs = f'id="{c["id"]}" source="{c["source"]}" path="{c["path"]}"'
        attrs += f' section="{where}"' if where else ""
        parts.append(f"<chunk {attrs}>\n{c['text']}\n</chunk>")
    return "\n\n".join(parts) + f"\n\nQuestion: {question}"


def _cap(headline: str) -> str:
    headline = " ".join(headline.split())
    if len(headline) <= HEADLINE_MAX_CHARS:
        return headline
    return headline[: HEADLINE_MAX_CHARS - 1].rsplit(" ", 1)[0] + "…"


@dataclass
class _Draft:
    headline: str = ""
    evidence: str | None = None
    bullets: list[str] = field(default_factory=list)
    cites: list[tuple[str, str | None]] = field(default_factory=list)
    conflict: str | None = None
    followup: str | None = None

    def add(self, tag: str, value: str) -> None:
        if not value:
            return
        if tag == "headline" and not self.headline:
            self.headline = _cap(value)
        elif tag == "evidence" and self.evidence is None:
            self.evidence = value
        elif tag == "bullet" and len(self.bullets) < MAX_BULLETS and value not in self.bullets:
            self.bullets.append(value)
        elif tag == "cite":
            self.cites.append(split_cite(value))
        elif tag == "conflict" and self.conflict is None:
            self.conflict = value
        elif tag == "followup" and self.followup is None:
            self.followup = value


class AnswerService:
    def __init__(
        self,
        llm: LLM | None = None,
        search: Callable[[str, int], list[dict]] | None = None,
    ) -> None:
        if search is None:
            from wingline.retrieval import search
        self._llm = llm or provider("llm", role="answer")
        self._search = search
        self._t = Thresholds.from_env()

    async def answer(
        self, detection: Detection, detect_ms: float = 0.0
    ) -> AsyncIterator[tuple[Answer, bool]]:
        """Yield (answer, is_final). Partials carry the unverified headline and bullets and
        no citations; the last item is the verified answer or an abstention.

        detect_ms comes from the caller (the detector runs before this); total_ms is
        detect_ms plus this call's wall time.
        """
        t0 = time.perf_counter()

        def ms(since: float) -> float:
            return round((time.perf_counter() - since) * 1000, 1)

        # ponytail: search() is sync (0.2-0.3 s warm in the live check) and blocks the loop; run
        # it in a worker thread with its own sqlite connection if replay at >1x speed stalls.
        chunks = self._search(detection.question_text, 8)
        retrieve_ms = ms(t0)

        d = _Draft()
        first_ms: float | None = None
        t_llm = time.perf_counter()
        shown = False

        def timings() -> Timings:
            return Timings(
                detect_ms=detect_ms,
                retrieve_ms=retrieve_ms,
                llm_first_token_ms=first_ms if first_ms is not None else ms(t_llm),
                llm_total_ms=ms(t_llm),
                total_ms=round(detect_ms + ms(t0), 1),
            )

        def partial() -> Answer:
            # model_construct: a partial has no citations yet, which the "answered" validator
            # rejects.
            # ponytail: partials reuse Answer with placeholder confidence "low"; add a
            # contract-level partial flag if the console ever shows confidence before final.
            return Answer.model_construct(
                detection_id=detection.id, status="answered", headline=d.headline,
                bullets=list(d.bullets), citations=[], confidence="low",
                follow_up_question=None, timings=timings(),
            )  # fmt: skip

        async def timed(stream: AsyncIterator[str]) -> AsyncIterator[str]:
            nonlocal first_ms
            async for piece in stream:
                if first_ms is None:
                    first_ms = ms(t_llm)
                yield piece

        try:
            stream = self._llm.stream(
                system=SYSTEM, prompt=prompt(detection.question_text, chunks), max_tokens=MAX_TOKENS
            )
            async for tag, value in fields(timed(stream)):
                n_bullets = len(d.bullets)
                d.add(tag, value)
                # Show the headline once EVIDENCE says it isn't a weak/none abstention; the
                # format puts EVIDENCE right after HEADLINE, so this costs one short line.
                if not shown and d.headline and d.evidence is not None:
                    if d.evidence.strip().lower() in EVIDENCE_POINTS:
                        shown = True
                        yield partial(), False
                elif shown and len(d.bullets) > n_bullets:
                    yield partial(), False
        except Exception:
            # An API error mid-call shows as an abstention with the closest sources rather
            # than a crashed card; the log keeps the cause.
            log.exception("answer LLM call failed; abstaining")

        valid = verify(d.cites, chunks)
        n_cited = len({chunk_id for chunk_id, _ in d.cites})  # a chunk cited twice counts once
        if n_cited > len(valid):
            log.info("verifier dropped %d of %d cited chunks", n_cited - len(valid), n_cited)
        conf, abstain = confidence(d.evidence, valid, n_cited, chunks, self._t)

        if abstain or not d.headline:
            closest = chunks[:ABSTAIN_SOURCES]
            yield (
                Answer(
                    detection_id=detection.id, status="abstained", headline=ABSTAIN_HEADLINE,
                    bullets=[],
                    citations=[Citation(chunk_id=c["id"], uri=c["uri"]) for c in closest],
                    confidence="low", follow_up_question=d.followup, timings=timings(),
                ),
                True,
            )  # fmt: skip
            return

        bullets = d.bullets
        if d.conflict:
            # SPEC §6.5: say so and cite both. Conflicting sources cap confidence at medium,
            # and at low when only one side survived the verifier.
            bullets = [f"Sources conflict: {d.conflict}", *bullets][:MAX_BULLETS]
            conf = "low" if len(valid) < 2 else "medium" if conf == "high" else conf
        yield (
            Answer(
                detection_id=detection.id, status="answered", headline=d.headline,
                bullets=bullets, citations=valid[:MAX_CITES], confidence=conf,
                follow_up_question=d.followup, timings=timings(),
            ),
            True,
        )  # fmt: skip
