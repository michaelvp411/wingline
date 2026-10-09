# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio

import pytest

from wingline.contracts import TranscriptEvent
from wingline.providers import LLM, STT, AudioFrame, Embedding, TranscriptSource, provider
from wingline.providers.stub import StubEmbedding, StubLLM, StubSource, StubSTT

EV = TranscriptEvent(
    id="e1", t_start=0, t_end=1, speaker="them", text="Does it support OIDC?",
    is_final=True, source="replay",
)  # fmt: skip


async def _collect(it):
    return [x async for x in it]


def test_source() -> None:
    src: TranscriptSource = StubSource([EV])
    assert asyncio.run(_collect(src.events())) == [EV]


def test_stt_drains_audio_then_emits() -> None:
    seen = []

    async def audio():
        for i in range(3):
            seen.append(i)
            yield AudioFrame(speaker="them", t=i * 0.1, pcm=b"\0\0" * 1600)

    stt: STT = StubSTT([EV])
    assert asyncio.run(_collect(stt.transcribe(audio()))) == [EV]
    assert seen == [0, 1, 2]


def test_llm_streams() -> None:
    llm: LLM = StubLLM("hello world")
    chunks = asyncio.run(_collect(llm.stream(system="s", prompt="p", max_tokens=10)))
    assert len(chunks) > 1 and "".join(chunks) == "hello world"


def test_embedding_deterministic_unit_vectors() -> None:
    emb: Embedding = StubEmbedding()
    a, b, c = emb.embed(["x", "x", "y"])
    assert a == b != c and len(a) == emb.dim
    assert abs(sum(v * v for v in a) - 1) < 1e-9


def test_provider_selection(monkeypatch) -> None:
    assert isinstance(provider("llm"), StubLLM)
    monkeypatch.setenv("WINGLINE_LLM", "nope")
    with pytest.raises(ValueError, match="choose one of"):
        provider("llm")
