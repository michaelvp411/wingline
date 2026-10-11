# SPDX-License-Identifier: AGPL-3.0-or-later
"""LiveCaptureSource, POST /live and the /audio WebSocket (D25). No network, no audio
hardware: a fake STT turns voiced audio into scripted events."""

import asyncio
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from wingline import app as app_module
from wingline import pipeline
from wingline.contracts import TranscriptEvent
from wingline.detect import Detector
from wingline.providers import SAMPLE_RATE, voiced
from wingline.sources import live as live_module
from wingline.sources.live import LiveCaptureSource


@pytest.fixture(autouse=True)
def no_index(monkeypatch, tmp_path):
    # StubAnswerer searches a real index when one exists; keep these tests offline and fast
    monkeypatch.setenv("WINGLINE_DB", str(tmp_path / "missing.db"))


def tone(s: float, amp: int = 3000) -> bytes:
    t = np.arange(int(s * SAMPLE_RATE)) / SAMPLE_RATE
    return (amp * np.sin(2 * np.pi * 220 * t)).astype("<i2").tobytes()


def silence(s: float) -> bytes:
    return b"\0" * (int(s * SAMPLE_RATE) * 2)


def frames(pcm: bytes, ms: int = 20) -> list[bytes]:
    n = SAMPLE_RATE * 2 * ms // 1000
    return [pcm[i : i + n] for i in range(0, len(pcm), n)]


class FakeSTT:
    """Emits a partial then a final with `texts[k]` for the k-th voiced run of audio."""

    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)

    async def transcribe(self, audio):
        start = end = None
        k = 0
        async for f in audio:
            if voiced(f.pcm):
                start = f.t if start is None else start
                end = f.t + len(f.pcm) / 2 / SAMPLE_RATE
            elif start is not None and self.texts:
                text = self.texts.pop(0)
                eid = f"live:{f.speaker}:{k}"
                for final in (False, True):
                    yield TranscriptEvent(
                        id=eid, t_start=start, t_end=end, speaker=f.speaker,
                        text=text if final else text[:5], is_final=final, source="live",
                    )  # fmt: skip
                start, k = None, k + 1


def test_voiced() -> None:
    assert voiced(tone(0.02)) and not voiced(silence(0.02)) and not voiced(b"")


def test_held_question_fires_on_silence_tick() -> None:
    """An unfinished "them" final is released by the source's quiet tick, on the audio
    clock, without waiting for another utterance (D20, D25)."""

    class LLM:
        async def stream(self, *, system, prompt, max_tokens):
            yield "KIND: technical_question\nQUESTION: Does it support SSO?"

    async def go():
        src = LiveCaptureSource(stt=lambda: FakeSTT("Does it support"))
        msgs: list[dict] = []
        run = asyncio.create_task(
            pipeline.run(src, Detector(LLM()), pipeline.StubAnswerer(), msgs.append)
        )
        await asyncio.sleep(0)
        st = src.open("them")
        for f in frames(silence(0.2) + tone(0.6) + silence(2.0), ms=100):
            src.push(st, f)
            await asyncio.sleep(0.01)  # let the fake STT and the pipeline keep up
        for _ in range(100):
            if any(m["type"] == "answer" and m["final"] for m in msgs):
                break
            await asyncio.sleep(0.01)
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        return src, msgs

    src, msgs = asyncio.run(go())
    det = next(m["detection"] for m in msgs if m["type"] == "detection")
    assert det.question_text == "Does it support SSO?"
    assert det.trigger_event_ids == ["live:them:0"]
    assert det.detected_at == pytest.approx(0.8 + 1.2, abs=0.11)  # t_end + silence
    final = next(m["answer"] for m in msgs if m["type"] == "answer" and m["final"])
    assert final.timings.stt_final_ms == src.stt_final_ms["live:them:0"] > 0
    assert src.closed.is_set()


def test_clock_counts_samples_and_resyncs_after_a_stall(monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr(live_module.time, "monotonic", lambda: now[0])

    async def go():
        src = LiveCaptureSource(stt=lambda: FakeSTT())
        now[0] += 0.5
        st = src.open("me")
        src.push(st, silence(0.1) + b"\1")  # odd byte carried to the next frame
        a = await st.frames.get()
        src.push(st, b"\0" + silence(0.1))
        b = await st.frames.get()
        now[0] += 5.0  # capture stalled
        src.push(st, silence(0.1))
        c = await st.frames.get()
        await src.close()
        return a, b, c

    a, b, c = asyncio.run(go())
    assert (a.t, a.speaker, len(a.pcm)) == (0.5, "me", 3200)
    assert b.t == pytest.approx(0.6) and len(b.pcm) == 3202
    assert c.t == pytest.approx(5.5)


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("WINGLINE_DB", str(tmp_path / "missing.db"))
    monkeypatch.setattr(pipeline, "default_detector", pipeline.StubDetector)
    monkeypatch.setattr(pipeline, "default_answerer", pipeline.StubAnswerer)
    monkeypatch.setattr(live_module, "provider", lambda kind: FakeSTT("Does it support SSO?"))
    monkeypatch.delenv("WINGLINE_STT", raising=False)
    app_module.hub = app_module.Hub()
    with TestClient(app_module.app) as c:
        yield c


def until(ws, pred) -> list[dict]:
    msgs = []
    while True:
        msgs.append(json.loads(ws.receive_text()))
        if pred(msgs[-1]):
            return msgs


def closed_with(client, path: str, **kw) -> tuple[int, str]:
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(path, **kw) as ws:
            ws.receive_bytes()
    return e.value.code, e.value.reason


def test_audio_without_a_live_run_is_refused(client) -> None:
    assert closed_with(client, "/audio?speaker=them") == (1008, "no live run")


def test_audio_rejects_browser_origins_and_bad_speakers(client) -> None:
    client.post("/live", json={})
    evil = {"Origin": "https://evil.example"}
    assert closed_with(client, "/audio?speaker=them", headers=evil)[0] == 1008
    assert closed_with(client, "/audio?speaker=bob") == (1008, "speaker must be me or them")
    client.post("/stop")


def test_live_end_to_end_over_websockets(client) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        assert client.post("/live", json={}).status_code == 202
        assert json.loads(ws.receive_text()) == {"type": "status", "state": "live"}
        assert client.post("/live", json={}).status_code == 409
        assert client.post("/replay", json={"fixture_id": "x"}).status_code == 404
        with client.websocket_connect("/audio?speaker=them") as audio:
            assert closed_with(client, "/audio?speaker=them")[0] == 1008  # one per speaker
            for f in frames(silence(0.1) + tone(0.3) + silence(0.2)):
                audio.send_bytes(f)
            msgs = until(ws, lambda m: m["type"] == "answer" and m["final"])
            assert client.post("/stop").status_code == 202
            with pytest.raises(WebSocketDisconnect) as e:
                audio.receive_bytes()
            assert e.value.code == 1000  # the run ended, so the capture socket is closed
        until(ws, lambda m: m == {"type": "status", "state": "idle"})
    events = [m["event"] for m in msgs if m["type"] == "transcript"]
    assert [(e["id"], e["is_final"], e["source"]) for e in events] == [
        ("live:them:0", False, "live"), ("live:them:0", True, "live"),
    ]  # fmt: skip
    assert events[1]["t_start"] == pytest.approx(0.1, abs=0.05)
    det = next(m["detection"] for m in msgs if m["type"] == "detection")
    assert det["trigger_event_ids"] == ["live:them:0"]
    assert msgs[-1]["answer"]["timings"]["stt_final_ms"] >= 0
    assert app_module.hub.live is None


def test_live_needs_a_configured_stt(client, monkeypatch) -> None:
    monkeypatch.setenv("WINGLINE_STT", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    r = client.post("/live", json={})
    assert r.status_code == 503 and "OPENAI_API_KEY" in r.json()["detail"]
    monkeypatch.setenv("WINGLINE_STT", "nope")
    assert client.post("/live", json={}).status_code == 503
