# SPDX-License-Identifier: AGPL-3.0-or-later
"""LiveCaptureSource: capture audio in, TranscriptEvents out (SPEC §1, §8; D6, D25).

The /audio WebSocket feeds one stream per speaker ("me" = mic, "them" = system audio)
through open() / push() / end(). Each stream gets its own STT stream; their events are
merged in arrival order. Frames are timed from the run's start (POST /live) by sample
count: a stream's clock starts at the wall time it connected, then advances
len(pcm) / 2 / SAMPLE_RATE per frame. If capture stalls for over MAX_GAP_S, the clock
jumps to the wall clock so later timestamps don't drift.

Silence ticks (D20): once a "them" final has arrived and the stream has had no voice and
no newer transcript for `silence_s` on its clock, the source calls the tick callback the
pipeline registered with set_tick(now), so a held unfinished question fires without
waiting for the next utterance. If frames stop arriving, the stream clock is extended
by wall time for this check.

stt_final_ms[event id] = how far the stream's clock had run past the final's t_end when
the final arrived: end of speech -> final received, for Timings.stt_final_ms.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable

from wingline.contracts import TranscriptEvent
from wingline.providers import SAMPLE_RATE, STT, AudioFrame, provider, voiced

MAX_GAP_S = 1.0
CLOSE_S = 3.0  # on stop, how long the STT streams get to finish cleanly
TICK_EVERY_S = 0.25
log = logging.getLogger(__name__)


class Stream:
    def __init__(self, speaker: str, t0: float) -> None:
        self.speaker = speaker
        self.t0 = t0  # call time of the first sample
        self.samples = 0
        self.rest = b""  # an odd trailing byte, kept for the next frame
        self.frames: asyncio.Queue[AudioFrame | None] = asyncio.Queue()
        self.open = True
        self.fed_at = time.monotonic()  # wall time of the last frame
        self.last_voice = self.last_text = t0
        self.armed = False  # a "them" final arrived; tick once the line goes quiet

    @property
    def clock(self) -> float:
        return self.t0 + self.samples / SAMPLE_RATE


class LiveCaptureSource:
    def __init__(self, stt: Callable[[], STT] | None = None, silence_s: float = 1.2) -> None:
        self.make_stt = stt or (lambda: provider("stt"))
        self.silence_s = silence_s
        self.started = time.monotonic()
        self.streams: dict[str, Stream] = {}
        self.stt_final_ms: dict[str, float] = {}
        # ponytail: one float per final utterance, never pruned; fine for a call's
        # hundreds of utterances. Prune once answered if runs ever last days.
        self.closed = asyncio.Event()
        self._out: asyncio.Queue[TranscriptEvent | float | BaseException] = asyncio.Queue()
        self._tasks: set[asyncio.Task] = set()
        self._tick: Callable[[float], None] | None = None

    def now(self) -> float:
        return time.monotonic() - self.started

    def set_tick(self, fn: Callable[[float], None]) -> None:
        self._tick = fn

    def open(self, speaker: str) -> Stream:
        if self.closed.is_set():
            raise RuntimeError("no live run")
        if (old := self.streams.get(speaker)) and old.open:
            raise RuntimeError(f"{speaker!r} is already streaming")
        st = self.streams[speaker] = Stream(speaker, self.now())
        t = asyncio.create_task(self._transcribe(st))
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return st

    def push(self, st: Stream, pcm: bytes) -> None:
        pcm = st.rest + pcm
        n = len(pcm) // 2 * 2
        pcm, st.rest = pcm[:n], pcm[n:]
        if not pcm or not st.open:
            return
        if self.now() - st.clock > MAX_GAP_S:
            st.samples = round((self.now() - st.t0) * SAMPLE_RATE)
        st.frames.put_nowait(AudioFrame(st.speaker, st.clock, pcm))
        st.samples += n // 2
        st.fed_at = time.monotonic()
        if st.speaker == "them":
            if voiced(pcm):
                st.last_voice = st.clock
            self._check_quiet(st, st.clock)

    def end(self, st: Stream) -> None:
        if st.open:
            st.open = False
            st.frames.put_nowait(None)

    def _check_quiet(self, st: Stream, now: float) -> None:
        if st.armed and now - max(st.last_voice, st.last_text) >= self.silence_s:
            st.armed = False
            self._out.put_nowait(now)

    async def _transcribe(self, st: Stream) -> None:
        async def frames() -> AsyncIterator[AudioFrame]:
            while (f := await st.frames.get()) is not None:
                yield f

        try:
            async for ev in self.make_stt().transcribe(frames()):
                if ev.is_final:
                    self.stt_final_ms[ev.id] = max(0.0, (st.clock - ev.t_end) * 1000)
                st.last_text = max(st.last_text, ev.t_end)
                st.armed = st.armed or ev.is_final
                self._out.put_nowait(ev)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # ponytail: any STT failure (network, auth, expired session) ends the whole
            # run with an error the console shows. Reconnect that stream instead once
            # live calls show transient drops.
            log.exception("STT stream %r failed", st.speaker)
            self._out.put_nowait(RuntimeError(f"STT stream {st.speaker!r} failed: {e}"))

    async def _ticker(self) -> None:
        """Silence check for a "them" stream whose frames stopped (closed or paused)."""
        while True:
            await asyncio.sleep(TICK_EVERY_S)
            if (st := self.streams.get("them")) and st.armed:
                idle = time.monotonic() - st.fed_at
                if idle > 2 * TICK_EVERY_S:
                    self._check_quiet(st, st.clock + idle)

    async def events(self) -> AsyncIterator[TranscriptEvent]:
        """Runs until cancelled (POST /stop); an STT failure ends it with that error."""
        ticker = asyncio.create_task(self._ticker())
        try:
            while True:
                item = await self._out.get()
                if isinstance(item, BaseException):
                    raise item
                if isinstance(item, float):
                    if self._tick:
                        self._tick(item)
                    continue
                yield item
        finally:
            ticker.cancel()
            await self.close()

    async def close(self) -> None:
        """End every stream, give the STT streams CLOSE_S to finish, then cancel them."""
        self.closed.set()
        for st in self.streams.values():
            self.end(st)
        if self._tasks:
            _, late = await asyncio.wait(set(self._tasks), timeout=CLOSE_S)
            for t in late:
                t.cancel()
            await asyncio.gather(*late, return_exceptions=True)
