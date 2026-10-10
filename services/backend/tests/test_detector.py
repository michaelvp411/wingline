# SPDX-License-Identifier: AGPL-3.0-or-later
"""Question detector (issue #14). No network: a scripted LLM stands in for stage 2."""

import asyncio

import pytest

from wingline.contracts import TranscriptEvent
from wingline.detect import Detector, gate, parse_reply, unfinished


class ScriptedLLM:
    """Returns the next scripted reply per call and records each prompt."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    async def stream(self, *, system: str, prompt: str, max_tokens: int):
        self.prompts.append(prompt)
        yield self.replies.pop(0)


def ev(i: int, speaker: str, text: str, t: float, final: bool = True) -> TranscriptEvent:
    return TranscriptEvent(
        id=f"u{i}", t_start=t, t_end=t + 1.0, speaker=speaker, text=text,
        is_final=final, source="replay",
    )  # fmt: skip


def run(det: Detector, events: list[TranscriptEvent], flush: bool = True):
    async def go():
        out = []
        for e in events:
            out += await det.detect(e)
        if flush:
            out += await det.flush()
        return out

    return asyncio.run(go())


TECH = "KIND: technical_question\nQUESTION: Does Coder support OIDC single sign-on?"


def test_me_questions_are_ignored() -> None:
    llm = ScriptedLLM()
    out = run(Detector(llm), [ev(1, "me", "Does it support OIDC?", 0)])
    assert out == [] and llm.prompts == []


def test_partials_are_ignored() -> None:
    llm = ScriptedLLM()
    out = run(Detector(llm), [ev(1, "them", "Does it support OIDC?", 0, final=False)])
    assert out == [] and llm.prompts == []


def test_social_question_rejected_by_kind_other() -> None:
    llm = ScriptedLLM("KIND: other\nQUESTION:")
    out = run(Detector(llm), [ev(1, "them", "Can you hear me okay?", 0)])
    assert out == [] and len(llm.prompts) == 1  # stage 1 fired, stage 2 said no


def test_plain_statement_never_reaches_stage2() -> None:
    llm = ScriptedLLM()
    assert run(Detector(llm), [ev(1, "them", "We have about forty engineers.", 0)]) == []
    assert llm.prompts == []


def test_pronoun_resolution_passes_through_rewrite() -> None:
    llm = ScriptedLLM("KIND: technical_question\nQUESTION: Can Coder run in an air-gapped network?")
    events = [
        ev(1, "them", "We run everything in an air-gapped network.", 0),
        ev(2, "me", "Got it.", 2),
        ev(3, "them", "Would it work there?", 4),
    ]
    [d] = run(Detector(llm), events)
    assert d.question_text == "Can Coder run in an air-gapped network?"
    assert d.kind == "technical_question" and d.trigger_event_ids == ["u3"]
    # the context window reached the LLM, labeled by speaker
    assert "them: We run everything in an air-gapped network.\nme: Got it." in llm.prompts[0]


def test_question_embedded_mid_statement_triggers() -> None:
    llm = ScriptedLLM(TECH)
    text = "Our security team, and I know they'll ask, does it support OIDC, they're strict."
    [d] = run(Detector(llm), [ev(1, "them", text, 0)])
    assert d.trigger_event_ids == ["u1"] and d.detected_at == 1.0


def test_buying_signal() -> None:
    llm = ScriptedLLM("KIND: buying_signal\nQUESTION: What is the price for 200 engineers?")
    [d] = run(Detector(llm), [ev(1, "them", "What would pricing look like for 200 people?", 0)])
    assert d.kind == "buying_signal"


def test_unfinished_sentence_fires_after_silence_in_stream_time() -> None:
    llm = ScriptedLLM(TECH)
    det = Detector(llm, silence_s=1.2)
    held = ev(1, "them", "So the thing I keep wondering about is the SSO and", 0)  # ends t=1.0
    assert run(det, [held], flush=False) == [] and llm.prompts == []
    # 1.1s of stream time later: still inside the window
    assert asyncio.run(det.tick(2.1)) == [] and llm.prompts == []
    [d] = asyncio.run(det.tick(2.2))
    assert d.trigger_event_ids == ["u1"] and d.detected_at == pytest.approx(2.2)


def test_continuation_within_silence_joins_the_turn() -> None:
    llm = ScriptedLLM(TECH)
    events = [
        ev(1, "them", "And for login, does it, um,", 0),  # held, ends t=1.0
        ev(2, "them", "support OIDC?", 1.5),  # within 1.2s: same turn
    ]
    [d] = run(Detector(llm), events)
    assert d.trigger_event_ids == ["u1", "u2"] and len(llm.prompts) == 1


def test_any_final_after_silence_releases_held_turn() -> None:
    llm = ScriptedLLM(TECH)
    events = [
        ev(1, "them", "I guess what I'm asking is whether the login with", 0),
        ev(2, "me", "Sure, go on.", 5),  # 4s later: the held turn fires first
    ]
    [d] = run(Detector(llm), events, flush=False)
    assert d.trigger_event_ids == ["u1"] and d.detected_at == pytest.approx(2.2)


def test_flush_fires_held_turn_at_end_of_call() -> None:
    llm = ScriptedLLM(TECH)
    [d] = run(Detector(llm), [ev(1, "them", "One more thing, the audit logs, do they", 0)])
    assert d.trigger_event_ids == ["u1"]


def test_helpers() -> None:
    assert gate("Can you hear me okay?") and gate("How do you handle upgrades")
    assert gate("I'm curious whether it supports SAML.")
    assert gate("Our infra team wants to know if it phones home.")
    assert gate("the worry is whether it does high availability.")
    assert not gate("We have about forty engineers.")
    assert unfinished("and the") and unfinished("So when we deploy it to the,")
    assert not unfinished("Does it support OIDC?") and not unfinished("That's great.")
    assert parse_reply("KIND: technical_question\nQUESTION: X?") == ("technical_question", "X?")
    assert parse_reply("**KIND:** buying_signal\n- QUESTION: Y?") == ("buying_signal", "Y?")
    assert parse_reply("KIND: technical_question\nQUESTION:") == ("other", "")
    assert parse_reply("garbage") == ("other", "")
