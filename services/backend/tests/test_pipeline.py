# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from wingline import app as app_module
from wingline import pipeline
from wingline.contracts import Answer, Detection, Timings, TranscriptEvent
from wingline.sources.replay import Fixture, ReplaySource

SAMPLE = Path(__file__).resolve().parents[3] / "eval" / "fixtures" / "sample-00-demo.json"


@pytest.fixture(autouse=True)
def no_index(monkeypatch, tmp_path):
    monkeypatch.setenv("WINGLINE_DB", str(tmp_path / "missing.db"))
    # plumbing tests; the real detector and answer service have their own
    monkeypatch.setattr(pipeline, "default_detector", pipeline.StubDetector)
    monkeypatch.setattr(pipeline, "default_answerer", pipeline.StubAnswerer)


def tiny(**kw) -> Fixture:
    events = [
        {"t": 0.0, "speaker": "me", "text": "Can you see my screen?"},
        {"t": 0.1, "speaker": "them", "text": "Does it support"},
        {"t": 0.1, "speaker": "them", "text": "Does it support SSO?", "is_final": True},
        {"t": 0.2, "speaker": "them", "text": "Great."},
        {"t": 0.3, "speaker": "them", "text": "What about audit logs?"},
    ]
    events[1]["is_final"] = False
    return Fixture.model_validate(
        {"id": "f", "title": "T", "seed_lock": "x", "events": events} | kw
    )


async def collect(src) -> list[TranscriptEvent]:
    return [e async for e in src.events()]


def test_sample_fixture_is_valid_and_unreviewed() -> None:
    f = Fixture.load(SAMPLE)
    assert f.questions and not any(q.reviewed for q in f.questions)


def test_fixture_validation() -> None:
    with pytest.raises(ValueError):
        Fixture.model_validate(
            {
                "id": "f",
                "title": "T",
                "seed_lock": "x",
                "events": [
                    {"t": 2.0, "speaker": "me", "text": "a"},
                    {"t": 1.0, "speaker": "me", "text": "b"},
                ],
            }
        )
    with pytest.raises(ValueError):  # typo'd field
        tiny(
            questions=[
                {
                    "qid": "q1",
                    "category": "answerable",
                    "standalone_question": "?",
                    "must_inclue": ["x"],
                }
            ]
        )
    with pytest.raises(ValueError):  # only final "them" lines are labeled
        tiny(labels={"non_question_events": [0]})
    with pytest.raises(ValueError):  # label points at a missing question
        tiny(labels={"question_events": [{"event_index": 2, "qid": "nope"}]})


def test_replay_fast_emits_in_order_with_timestamps() -> None:
    f = Fixture.load(SAMPLE)
    events = asyncio.run(collect(ReplaySource(f, "fast")))
    assert [e.text for e in events] == [e.text for e in f.events]
    assert [e.t_end for e in events] == [e.t for e in f.events]
    assert all(e.t_start == e.t_end and e.source == "replay" for e in events)
    # the partial at index 4 and its final at 5 share one id; everything else is unique
    assert events[4].id == events[5].id == "sample-00-demo:4"
    assert events[6].id == "sample-00-demo:6"
    assert len({e.id for e in events}) == len(events) - 1


def test_replay_realtime_waits_for_timestamps() -> None:
    t0 = time.perf_counter()
    asyncio.run(collect(ReplaySource(tiny(), "realtime")))
    assert 0.25 <= time.perf_counter() - t0 < 2.0


def test_pipeline_end_to_end_with_stubs() -> None:
    f = Fixture.load(SAMPLE)
    r = asyncio.run(pipeline.replay_fixture(f))
    them_q = [e.id for e in r.events if e.is_final and e.speaker == "them" and e.text.endswith("?")]
    assert them_q == [
        "sample-00-demo:1",
        "sample-00-demo:4",
        "sample-00-demo:8",
        "sample-00-demo:10",
    ]
    assert [d.trigger_event_ids[0] for d in r.detections] == them_q  # never "me" (event 0)
    assert sorted(a.detection_id for a in r.answers) == sorted(d.id for d in r.detections)
    for a in r.answers:
        assert a.status == "abstained" and "Stub" in a.headline and a.citations == []
        assert a.timings.retrieve_ms == 0 and a.timings.llm_total_ms == 0
        assert a.timings.total_ms >= a.timings.detect_ms >= 0
    assert set(r.first_text_ms) == {d.id for d in r.detections} and not r.errors


def test_answers_run_concurrently() -> None:
    class Slow:
        async def answer(self, d: Detection, detect_ms: float = 0.0):
            await asyncio.sleep(0.3)
            t = Timings(
                detect_ms=0, retrieve_ms=0, llm_first_token_ms=0, llm_total_ms=0, total_ms=300
            )
            yield (
                Answer(
                    detection_id=d.id,
                    status="abstained",
                    headline="x",
                    bullets=[],
                    citations=[],
                    confidence="low",
                    timings=t,
                ),
                True,
            )

    t0 = time.perf_counter()
    r = asyncio.run(pipeline.replay_fixture(tiny(), answerer=Slow()))
    assert len(r.answers) == 2 and time.perf_counter() - t0 < 0.55


def test_detector_flushed_at_end_of_source() -> None:
    class Holding(pipeline.StubDetector):
        async def detect(self, event):
            self.held = await super().detect(event) or getattr(self, "held", [])
            return []

        async def flush(self):
            return self.held

    r = asyncio.run(pipeline.replay_fixture(tiny(), detector=Holding()))
    assert [d.question_text for d in r.detections] == ["What about audit logs?"]
    assert len(r.answers) == 1


def test_stub_answerer_lists_closest_sources(monkeypatch, tmp_path) -> None:
    db = tmp_path / "x.db"
    db.touch()
    monkeypatch.setenv("WINGLINE_DB", str(db))

    async def fake_search(q):
        return [{"id": f"c{i}", "uri": f"doc://d/p#h{i}"} for i in range(5)]

    monkeypatch.setattr(pipeline, "search", fake_search)
    r = asyncio.run(pipeline.replay_fixture(tiny()))
    assert all([c.chunk_id for c in a.citations] == ["c0", "c1", "c2"] for a in r.answers)


# --- API ---


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WINGLINE_FIXTURES", str(SAMPLE.parent))
    app_module.hub = app_module.Hub()
    with TestClient(app_module.app) as c:
        yield c


def until(ws, pred) -> list[dict]:
    msgs = []
    while True:
        m = json.loads(ws.receive_text())
        msgs.append(m)
        if pred(m):
            return msgs


def test_fixtures_and_index_status(client) -> None:
    assert {"id": "sample-00-demo", "title": Fixture.load(SAMPLE).title} in client.get(
        "/fixtures"
    ).json()
    assert client.get("/index/status").json() == {"sources": []}


def test_replay_over_websocket(client) -> None:
    with client.websocket_connect("/ws") as ws:
        assert json.loads(ws.receive_text()) == {"type": "status", "state": "idle"}
        r = client.post("/replay", json={"fixture_id": "sample-00-demo", "speed": "fast"})
        assert r.status_code == 202
        msgs = until(ws, lambda m: m == {"type": "status", "state": "idle"})
    assert msgs[0] == {"type": "status", "state": "replaying", "fixture_id": "sample-00-demo"}
    kinds = [m["type"] for m in msgs]
    assert kinds.count("transcript") == 12 and kinds.count("detection") == 4
    finals = [m for m in msgs if m["type"] == "answer" and m["final"]]
    assert len(finals) == 4
    TranscriptEvent.model_validate(next(m for m in msgs if m["type"] == "transcript")["event"])
    Answer.model_validate(finals[0]["answer"])


def test_unknown_fixture_404(client) -> None:
    r = client.post("/replay", json={"fixture_id": "nope", "speed": "fast"})
    assert r.status_code == 404


def test_stop_cancels_realtime_replay(client) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        client.post("/replay", json={"fixture_id": "sample-00-demo", "speed": "realtime"})
        until(ws, lambda m: m["type"] == "transcript")  # first line at t=1.0
        assert client.post("/stop").status_code == 202
        until(ws, lambda m: m == {"type": "status", "state": "idle"})
    assert app_module.hub.source_task is None


def test_ask_sends_detection_then_answer(client) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        assert client.post("/ask", json={"question": "Does it support SSO?"}).status_code == 202
        msgs = until(ws, lambda m: m["type"] == "answer" and m["final"])
    det = msgs[0]["detection"]
    assert msgs[0]["type"] == "detection" and det["trigger_event_ids"] == []
    assert det["question_text"] == "Does it support SSO?"
    assert all(m["answer"]["detection_id"] == det["id"] for m in msgs[1:])


def test_websocket_rejects_foreign_origin(client) -> None:
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"Origin": "https://evil.example"}) as ws:
            ws.receive_text()
    with client.websocket_connect("/ws", headers={"Origin": "tauri://localhost"}) as ws:
        assert json.loads(ws.receive_text())["type"] == "status"


def test_cors_preflight_for_post(client) -> None:
    pre = {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    }
    r = client.options("/ask", headers={"Origin": "tauri://localhost"} | pre)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "tauri://localhost"
    r = client.options("/ask", headers={"Origin": "https://evil.example"} | pre)
    assert r.status_code >= 400 and "access-control-allow-origin" not in r.headers
    assert client.post("/stop", headers={"Origin": "https://evil.example"}).status_code == 403
