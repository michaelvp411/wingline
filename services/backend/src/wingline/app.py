# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI entry point. Binds to 127.0.0.1 only; SPEC §10 requires auth before binding elsewhere.

HTTP for control, one WebSocket (/ws) for events (D8). Messages are listed in
wingline.pipeline, plus {"type": "status", "state": "idle" | "replaying" | "live",
"fixture_id"?: str}, sent on connect and on every change.

Live capture (D25): POST /live starts a run on a LiveCaptureSource; the capture core
then opens one WebSocket per stream, /audio?speaker=me|them, and sends binary frames of
16 kHz mono s16le PCM. Closing the socket ends that stream; POST /stop ends the run.
"""

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from pydantic_core import to_jsonable_python

from wingline import pipeline
from wingline.env import load_env
from wingline.providers import TranscriptSource, provider
from wingline.sources.live import LiveCaptureSource
from wingline.sources.replay import Fixture, ReplaySource

HOST = "127.0.0.1"
REPO = Path(__file__).resolve().parents[4]
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if pipeline.index_path().exists():
        pipeline.warm_up()
    yield


app = FastAPI(title="Wingline", lifespan=lifespan)
# The desktop webview is a different origin: Vite dev server, then Tauri on macOS and Windows.
DESKTOP_ORIGINS = ["http://localhost:5173", "tauri://localhost", "http://tauri.localhost"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=DESKTOP_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["content-type"],
)


@app.middleware("http")
async def reject_other_origins(request: Request, call_next):
    # CORS only hides responses; a web page could still fire a simple POST (/stop) at
    # localhost. Browsers always send Origin cross-site, so refuse unknown ones outright.
    origin = request.headers.get("origin")
    if origin is not None and origin not in DESKTOP_ORIGINS:
        return JSONResponse({"detail": "origin not allowed"}, status_code=403)
    return await call_next(request)


def fixtures_dir() -> Path:
    return Path(os.environ.get("WINGLINE_FIXTURES", REPO / "eval" / "fixtures"))


def load_fixtures() -> dict[str, Fixture]:
    # ponytail: re-reads the folder per request, fine for tens of files; cache by mtime
    # if fixtures ever number in the hundreds.
    out = {}
    for p in sorted(fixtures_dir().glob("*.json")):
        try:
            f = Fixture.load(p)
        except (ValidationError, OSError) as e:
            log.warning("skipping fixture %s: %s", p, e)
            continue
        out[f.id] = f
    return out


class Hub:
    """Connected clients, the running source, and the in-flight /ask answers."""

    def __init__(self) -> None:
        # ponytail: unbounded per-client queues; one local console reads fast. Bound them
        # and drop slow clients if a client ever stalls the backend.
        self.clients: set[asyncio.Queue[str]] = set()
        self.status: dict = {"type": "status", "state": "idle"}
        self.source_task: asyncio.Task | None = None
        self.live: LiveCaptureSource | None = None
        self.asks: set[asyncio.Task] = set()

    def emit(self, msg: dict) -> None:
        text = json.dumps(msg, default=to_jsonable_python)
        for q in self.clients:
            q.put_nowait(text)

    def set_status(self, state: str, fixture_id: str | None = None) -> None:
        self.status = {"type": "status", "state": state}
        if fixture_id:
            self.status["fixture_id"] = fixture_id
        self.emit(self.status)

    async def stop_source(self) -> None:
        if t := self.source_task:
            self.source_task, self.live = None, None
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)
            self.set_status("idle")

    async def stop(self) -> None:
        await self.stop_source()
        for t in list(self.asks):
            t.cancel()
        await asyncio.gather(*self.asks, return_exceptions=True)

    def start(self, source: TranscriptSource, state: str, fixture_id: str | None = None) -> None:
        async def go() -> None:
            try:
                await pipeline.run(
                    source, pipeline.default_detector(), pipeline.default_answerer(), self.emit
                )
            except Exception as e:
                log.exception("%s run failed", state)
                self.emit({"type": "error", "message": f"{state} failed: {e}"})
            if self.source_task is asyncio.current_task():  # ended on its own, not stopped
                self.source_task, self.live = None, None
                self.set_status("idle")

        self.source_task = asyncio.create_task(go())
        self.set_status(state, fixture_id)

    def start_replay(self, fixture: Fixture, speed: Literal["realtime", "fast"]) -> None:
        self.start(ReplaySource(fixture, speed), "replaying", fixture.id)

    def start_live(self) -> None:
        self.live = LiveCaptureSource()
        self.start(self.live, "live")

    def ask(self, question: str) -> None:
        d = pipeline.ask_detection(question)
        self.emit({"type": "detection", "detection": d})
        t = asyncio.create_task(pipeline.answer(pipeline.default_answerer(), d, 0.0, self.emit))
        self.asks.add(t)
        t.add_done_callback(self.asks.discard)


hub = Hub()


class ReplayRequest(BaseModel):
    fixture_id: str
    speed: Literal["realtime", "fast"] = "realtime"


class AskRequest(BaseModel):
    question: str


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/fixtures")
def fixtures() -> list[dict[str, str]]:
    return [{"id": f.id, "title": f.title} for f in load_fixtures().values()]


@app.get("/index/status")
def index_status() -> dict:
    path = pipeline.index_path()
    if not path.exists():
        return {"sources": []}
    from wingline.retrieval import store

    db = store.connect(path)
    try:
        rows = store.index_as_of(db)
    finally:
        db.close()
    return {"sources": [{"name": n, "sha": s, "indexed_at": t} for n, s, t in rows]}


@app.post("/replay", status_code=202)
async def replay(req: ReplayRequest) -> dict:
    fixture = load_fixtures().get(req.fixture_id)
    if fixture is None:
        raise HTTPException(404, f"no fixture {req.fixture_id!r}")
    await hub.stop_source()
    hub.start_replay(fixture, req.speed)
    return {}


@app.post("/live", status_code=202)
async def live() -> dict:
    if hub.source_task:
        raise HTTPException(409, "a replay or live run is active; POST /stop first")
    try:
        # Fail now on a bad WINGLINE_STT or a missing key, not mid-call. In a thread: the
        # first call imports every provider module, which takes seconds on a cold disk.
        await asyncio.to_thread(provider, "stt")
    except ValueError as e:
        raise HTTPException(503, str(e)) from e
    hub.start_live()
    return {}


@app.post("/stop", status_code=202)
async def stop() -> dict:
    await hub.stop()
    return {}


@app.post("/ask", status_code=202)
async def ask(req: AskRequest) -> dict:
    if not req.question.strip():
        raise HTTPException(422, "empty question")
    hub.ask(req.question)
    return {}


@app.websocket("/ws")
async def ws(socket: WebSocket) -> None:
    # The CORS middleware doesn't cover WebSockets. No Origin means a non-browser local
    # client (a script, the eval), which could call the HTTP API directly anyway.
    origin = socket.headers.get("origin")
    if origin is not None and origin not in DESKTOP_ORIGINS:
        await socket.close(code=1008)
        return
    await socket.accept()
    q: asyncio.Queue[str] = asyncio.Queue()
    q.put_nowait(json.dumps(hub.status))
    hub.clients.add(q)

    async def drain_incoming() -> None:  # notices the disconnect; clients send nothing
        try:
            while True:
                await socket.receive_text()
        except WebSocketDisconnect:
            pass

    reader = asyncio.create_task(drain_incoming())
    try:
        while True:
            get = asyncio.create_task(q.get())
            done, _ = await asyncio.wait({get, reader}, return_when=asyncio.FIRST_COMPLETED)
            if reader in done:
                get.cancel()
                break
            await socket.send_text(get.result())
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(q)
        reader.cancel()


@app.websocket("/audio")
async def audio(socket: WebSocket, speaker: str = "") -> None:
    # The capture core sends no Origin; a browser page must not be able to inject audio.
    origin = socket.headers.get("origin")
    if origin is not None and origin not in DESKTOP_ORIGINS:
        await socket.close(code=1008)
        return
    await socket.accept()
    src = hub.live
    if speaker not in ("me", "them"):
        await socket.close(code=1008, reason="speaker must be me or them")
        return
    try:
        if src is None:
            raise RuntimeError("no live run")
        st = src.open(speaker)
    except RuntimeError as e:
        await socket.close(code=1008, reason=str(e))
        return

    async def read() -> None:
        while (msg := await socket.receive())["type"] != "websocket.disconnect":
            if msg.get("bytes"):
                src.push(st, msg["bytes"])

    reader = asyncio.create_task(read())
    run_over = asyncio.create_task(src.closed.wait())
    try:
        await asyncio.wait({reader, run_over}, return_when=asyncio.FIRST_COMPLETED)
        if not reader.done():
            await socket.close(code=1000, reason="live run ended")
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        reader.cancel()
        run_over.cancel()
        src.end(st)


def main() -> None:
    load_env()
    uvicorn.run(app, host=HOST, port=int(os.environ.get("WINGLINE_PORT", "8765")))
