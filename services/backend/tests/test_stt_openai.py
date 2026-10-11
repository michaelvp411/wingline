# SPDX-License-Identifier: AGPL-3.0-or-later
"""OpenAI Realtime transcription adapter against a local fake server (no network).

The fake speaks the event shapes recorded from the real API on 2026-10-11 (D25): deltas
carry the turn's item id before the commit for the live models and after it for the
others; `input_audio_buffer.committed` then `...transcription.completed`.
"""

import asyncio
import base64
import json

import numpy as np
import pytest
from websockets.asyncio.server import serve

from wingline.providers import SAMPLE_RATE, AudioFrame
from wingline.providers.stt_openai import OpenAISTT, Resampler
from wingline.sources.live import LiveCaptureSource


def tone(s: float) -> bytes:
    t = np.arange(int(s * SAMPLE_RATE)) / SAMPLE_RATE
    return (3000 * np.sin(2 * np.pi * 220 * t)).astype("<i2").tobytes()


def silence(s: float) -> bytes:
    return b"\0" * (int(s * SAMPLE_RATE) * 2)


async def send(ws, kind: str, item: str, **kw) -> None:
    await ws.send(json.dumps({"type": kind, "item_id": item, "content_index": 0, **kw}))


DELTA = "conversation.item.input_audio_transcription.delta"
DONE = "conversation.item.input_audio_transcription.completed"


async def fake_openai(ws, log: dict, texts: list[str], live: bool) -> None:
    """One transcription session: deltas then a final per committed turn."""
    log["session"] = json.loads(await ws.recv())
    n, appended, item = 0, 0, None
    async for raw in ws:
        m = json.loads(raw)
        log.setdefault("types", []).append(m["type"])
        if m["type"] == "input_audio_buffer.append":
            appended += len(base64.b64decode(m["audio"]))
            if live and item is None:  # live models stream deltas while audio arrives
                item = f"item_{n}"
                word = texts[n].split()[0]
                await send(ws, DELTA, item, delta=word)
        elif m["type"] == "input_audio_buffer.commit":
            item = item or f"item_{n}"
            committed = {"type": "input_audio_buffer.committed", "item_id": item}
            await ws.send(json.dumps(committed | {"previous_item_id": None}))
            if not live:
                await send(ws, DELTA, item, delta=texts[n][:4])
            await send(ws, DONE, item, transcript=texts[n])
            n, item = n + 1, None
    log["appended_bytes"] = appended


async def transcribe(model: str, pcm: bytes, texts: list[str], t0: float = 10.0):
    log: dict = {}
    live = model in ("gpt-live-transcribe", "gpt-realtime-whisper")
    async with serve(lambda ws: fake_openai(ws, log, texts, live), "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        stt = OpenAISTT(model=model, api_key="test", url=f"ws://127.0.0.1:{port}")

        async def audio():
            step = SAMPLE_RATE * 2 // 50  # 20 ms frames
            for i in range(0, len(pcm), step):
                yield AudioFrame("them", t0 + i / 2 / SAMPLE_RATE, pcm[i : i + step])

        events = [e async for e in stt.transcribe(audio())]
    return events, log


TEXTS = ["Does it support SAML?", "And audit logs?"]
CALL = silence(0.5) + tone(1.0) + silence(0.6) + tone(0.4) + silence(0.5)


@pytest.mark.parametrize("model", ["gpt-live-transcribe", "gpt-transcribe"])
def test_turns_partials_and_finals_share_an_id(model) -> None:
    events, log = asyncio.run(transcribe(model, CALL, TEXTS))
    finals = [e for e in events if e.is_final]
    assert [e.text for e in finals] == TEXTS
    assert all(e.source == "live" and e.speaker == "them" for e in events)
    for f in finals:  # each final replaces partials with its id, as in replay
        assert f.id.startswith("live:them:item_")
        assert any(not e.is_final and e.id == f.id for e in events[: events.index(f)])
    # VAD times on the call clock (frames start at t=10): speech 10.5-11.5 and 12.1-12.5
    assert (finals[0].t_start, finals[0].t_end) == pytest.approx((10.5, 11.5), abs=0.03)
    assert (finals[1].t_start, finals[1].t_end) == pytest.approx((12.1, 12.5), abs=0.03)
    assert log["types"].count("input_audio_buffer.commit") == 2
    # silence between turns isn't sent; only speech plus the 0.3 s preroll and the tail
    assert log["appended_bytes"] < (1.0 + 0.4 + 2 * (0.3 + 0.3 + 0.02)) * 24_000 * 2


def test_session_config() -> None:
    _, log = asyncio.run(transcribe("gpt-live-transcribe", CALL, TEXTS))
    audio = log["session"]["session"]["audio"]["input"]
    assert log["session"]["session"]["type"] == "transcription"
    assert audio["format"] == {"type": "audio/pcm", "rate": 24000}
    assert audio["turn_detection"] is None
    assert audio["transcription"] == {
        "model": "gpt-live-transcribe", "languages": ["en"], "delay": "low",
    }  # fmt: skip
    _, log = asyncio.run(transcribe("gpt-4o-transcribe", CALL, TEXTS))
    tr = log["session"]["session"]["audio"]["input"]["transcription"]
    assert tr == {"model": "gpt-4o-transcribe", "language": "en"}


def test_a_blip_is_cleared_not_committed() -> None:
    blip = silence(0.2) + tone(0.04) + silence(0.6)
    events, log = asyncio.run(transcribe("gpt-transcribe", blip, TEXTS))
    assert events == [] and "input_audio_buffer.commit" not in log["types"]
    assert "input_audio_buffer.clear" in log["types"]


def test_needs_a_key(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        OpenAISTT()


def test_model_from_env(monkeypatch) -> None:
    monkeypatch.setenv("WINGLINE_STT_MODEL", "gpt-transcribe")
    assert OpenAISTT(api_key="k").model == "gpt-transcribe"


def test_resampler_is_continuous_across_chunks() -> None:
    pcm = tone(0.1)
    r = Resampler()
    out = b"".join(r(pcm[i : i + 322]) for i in range(0, len(pcm), 322))  # odd-sized pieces
    assert out == Resampler()(pcm)
    assert len(out) // 2 == pytest.approx(len(pcm) // 2 * 1.5, abs=3)
    y = np.frombuffer(out, "<i2").astype(float)
    t = np.arange(len(y)) / 24_000
    assert np.max(np.abs(y - 3000 * np.sin(2 * np.pi * 220 * t))) < 30


def test_live_source_with_the_openai_adapter() -> None:
    """The source feeds /audio-style frames through the adapter and times its finals."""

    async def go():
        log: dict = {}
        async with serve(lambda ws: fake_openai(ws, log, TEXTS, True), "127.0.0.1", 0) as srv:
            url = f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}"
            src = LiveCaptureSource(stt=lambda: OpenAISTT(api_key="t", url=url))
            st = src.open("them")
            step = SAMPLE_RATE * 2 // 50
            for i in range(0, len(CALL), step):
                src.push(st, CALL[i : i + step])
            src.end(st)
            events = []
            async for e in src.events():
                events.append(e)
                if sum(x.is_final for x in events) == 2:
                    break
            return events, src

    events, src = asyncio.run(go())
    finals = [e for e in events if e.is_final]
    assert [e.text for e in finals] == TEXTS
    assert finals[0].t_start == pytest.approx(0.5, abs=0.05)
    assert set(src.stt_final_ms) == {e.id for e in finals}
