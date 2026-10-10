# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio

from wingline.answer import ABSTAIN_HEADLINE, HEADLINE_MAX_CHARS, AnswerService
from wingline.contracts import Answer, Detection
from wingline.providers.stub import StubLLM

CHUNKS = [
    {"id": f"c{i}", "source": "coder", "path": f"docs/{i}.md", "symbol": None,
     "heading_path": ["Guide", f"S{i}"], "uri": f"doc://coder/docs/{i}.md#s{i}",
     "score": 0.03 - i * 0.001, "text": text}
    for i, text in enumerate([
        "Coder supports OpenID Connect (OIDC) for single sign-on.",
        "The default rate limit is 512 requests per minute.",
        "Older releases documented a rate limit of 100 requests per minute.",
        "Unrelated text about templates.",
    ])
]  # fmt: skip
DET = Detection(
    id="d1", trigger_event_ids=["e1"], kind="technical_question",
    question_text="Does Coder support OIDC?", detected_at=1.0,
)  # fmt: skip


def run(reply: str) -> list[tuple[Answer, bool]]:
    svc = AnswerService(llm=StubLLM(reply), search=lambda q, k: CHUNKS)

    async def collect():
        return [x async for x in svc.answer(DET, detect_ms=400.0)]

    return asyncio.run(collect())


GOOD = """HEADLINE: Yes, Coder supports OIDC single sign-on.
EVIDENCE: strong
BULLET: Configure it with your identity provider.
BULLET: Works with any OIDC provider.
CITE: c0 | Coder supports OpenID Connect (OIDC) for single sign-on.
FOLLOWUP: Which identity provider do you use?"""


def test_answer_streams_headline_before_bullets_then_final() -> None:
    out = run(GOOD)
    partials, (final, is_final) = out[:-1], out[-1]
    assert is_final and not any(f for _, f in partials)
    assert [len(a.bullets) for a, _ in partials] == [0, 1, 2]
    assert all(a.headline.startswith("Yes") and a.citations == [] for a, _ in partials)
    assert final.status == "answered" and final.confidence == "high"
    assert [c.chunk_id for c in final.citations] == ["c0"]
    assert final.follow_up_question == "Which identity provider do you use?"
    Answer.model_validate(final.model_dump())


def test_timings_present() -> None:
    t = run(GOOD)[-1][0].timings
    assert t.detect_ms == 400.0
    assert t.retrieve_ms >= 0 and t.llm_first_token_ms >= 0
    assert t.llm_total_ms >= t.llm_first_token_ms
    assert t.total_ms >= t.detect_ms + t.retrieve_ms


def test_fabricated_citation_forces_abstention_with_closest_sources() -> None:
    reply = GOOD.replace("CITE: c0 | Coder supports", "CITE: c9 | Coder supports")
    final, _ = run(reply)[-1]
    assert final.status == "abstained" and final.headline == ABSTAIN_HEADLINE
    assert final.bullets == [] and final.confidence == "low"
    assert [c.chunk_id for c in final.citations] == ["c0", "c1", "c2"]
    assert all(c.quote is None for c in final.citations)


def test_altered_quote_dropped_but_valid_one_kept() -> None:
    reply = GOOD + "\nCITE: c1 | The default rate limit is 1000 requests per minute."
    reply += "\nCITE: c0 | OIDC"  # a second cite of c0 is not a dropped chunk
    final, _ = run(reply)[-1]
    assert final.status == "answered" and [c.chunk_id for c in final.citations] == ["c0"]
    assert final.confidence == "medium"  # a dropped citation costs a point


def test_evidence_none_abstains_and_hides_the_headline() -> None:
    reply = "HEADLINE: The chunks do not say.\nEVIDENCE: none\nCITE: c3 | Unrelated text"
    out = run(reply)
    assert len(out) == 1  # no partial headline shown for a coming abstention
    assert out[0][0].status == "abstained"


def test_conflict_is_reported_and_cites_both() -> None:
    reply = """HEADLINE: The docs disagree: 512 or 100 requests per minute.
EVIDENCE: partial
CONFLICT: one page says 512 per minute, an older one says 100
CITE: c1 | The default rate limit is 512 requests per minute.
CITE: c2 | documented a rate limit of 100 requests per minute."""
    final, _ = run(reply)[-1]
    assert final.status == "answered"
    assert final.bullets[0].startswith("Sources conflict: one page says 512")
    assert [c.chunk_id for c in final.citations] == ["c1", "c2"]
    assert final.confidence in ("low", "medium")


def test_over_long_output_is_truncated_not_rejected() -> None:
    long = "word " * 200
    reply = (
        f"HEADLINE: {long}\nEVIDENCE: strong\n"
        + "".join(f"BULLET: b{i}\n" for i in range(6))
        + "".join(f"CITE: c{i} | {CHUNKS[i]['text']}\n" for i in range(4))
    )
    final, _ = run(reply)[-1]
    assert len(final.headline) <= HEADLINE_MAX_CHARS and final.headline.endswith("…")
    assert final.bullets == ["b0", "b1", "b2"]
    assert len(final.citations) == 3


def test_llm_error_abstains() -> None:
    class Boom:
        async def stream(self, **kw):
            yield "HEADLINE: partial"
            raise RuntimeError("api down")

    svc = AnswerService(llm=Boom(), search=lambda q, k: CHUNKS)

    async def collect():
        return [x async for x in svc.answer(DET)]

    final, is_final = asyncio.run(collect())[-1]
    assert is_final and final.status == "abstained"
