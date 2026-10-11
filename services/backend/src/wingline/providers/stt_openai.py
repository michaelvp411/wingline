# SPDX-License-Identifier: AGPL-3.0-or-later
"""OpenAI Realtime transcription, WINGLINE_STT=openai (decision D25).

One WebSocket per capture stream to `wss://api.openai.com/v1/realtime?intent=transcription`,
a session of type "transcription" with 24 kHz PCM in and `turn_detection: null`.
gpt-live-transcribe and gpt-realtime-whisper reject server VAD, so a client-side energy
VAD commits each turn after `silence_ms` of quiet, for every model (one code path).
The live models stream deltas while the person talks; the others (gpt-transcribe,
gpt-4o-*-transcribe) send theirs after the commit. Either way the
`...input_audio_transcription.completed` event is the final.

Every event of one turn has the id `live:<speaker>:<item_id>`, so a final replaces its
partials as in replay. Times come from the VAD on the call clock: the API gives none.
Audio is resampled 16 -> 24 kHz here; silence between turns isn't sent at all.
"""

import asyncio
import base64
import json
import logging
import os
from collections import deque
from collections.abc import AsyncIterator

import numpy as np
from websockets.asyncio.client import connect

from wingline.contracts import TranscriptEvent
from wingline.providers import SAMPLE_RATE, AudioFrame, voiced

URL = "wss://api.openai.com/v1/realtime?intent=transcription"
RATE = 24_000  # the only rate a transcription session accepts
DEFAULT_MODEL = "gpt-live-transcribe"  # S2, D25
DELAY_MODELS = {"gpt-live-transcribe", "gpt-realtime-whisper"}  # accept `delay`
PREROLL_S = 0.3  # audio sent from before the voice onset, so the first word isn't clipped
MIN_SPEECH_S = 0.1  # a shorter blip is cleared, not committed (commit needs >= 100 ms)
MAX_TURN_S = 15.0  # commit anyway, so a mic that never reads quiet still gets finals
DRAIN_S = 5.0  # at end of stream, how long to wait for outstanding finals

log = logging.getLogger(__name__)


class Resampler:
    """16 kHz -> 24 kHz s16le by linear interpolation, continuous across chunks."""

    def __init__(self) -> None:
        self.rest = np.zeros(0, np.float32)  # input not yet consumed (one lookahead sample)

    def __call__(self, pcm: bytes) -> bytes:
        x = np.concatenate([self.rest, np.frombuffer(pcm, "<i2").astype(np.float32)])
        n = (len(x) - 1) // 2  # 2 input samples -> 3 output samples, needs one ahead
        if n <= 0:
            self.rest = x
            return b""
        y = np.interp(np.arange(3 * n) * (2 / 3), np.arange(len(x)), x)
        self.rest = x[2 * n :]
        return np.round(y).astype("<i2").tobytes()


class OpenAISTT:
    def __init__(
        self,
        *,
        model: str | None = None,
        api_key: str | None = None,
        url: str = URL,
        silence_ms: int | None = None,
        delay: str | None = None,
    ) -> None:
        self.key = api_key or os.environ.get("OPENAI_API_KEY")
        if not self.key:
            raise ValueError("WINGLINE_STT=openai needs OPENAI_API_KEY (environment or .env)")
        self.model = model or os.environ.get("WINGLINE_STT_MODEL") or DEFAULT_MODEL
        self.url = url
        ms = silence_ms or int(os.environ.get("WINGLINE_STT_SILENCE_MS", "300"))
        self.silence_s = ms / 1000
        self.delay = delay or os.environ.get("WINGLINE_STT_DELAY") or "low"

    def session(self) -> dict:
        tr: dict = {"model": self.model, "language": "en"}
        if self.model == "gpt-live-transcribe":  # takes `languages`, not `language`
            tr = {"model": self.model, "languages": ["en"]}
        if self.model in DELAY_MODELS:
            tr["delay"] = self.delay
        audio = {"format": {"type": "audio/pcm", "rate": RATE}, "transcription": tr}
        audio["turn_detection"] = None
        session = {"type": "transcription", "audio": {"input": audio}}
        return {"type": "session.update", "session": session}

    async def transcribe(self, audio: AsyncIterator[AudioFrame]) -> AsyncIterator[TranscriptEvent]:
        first = await anext(audio, None)
        if first is None:
            return
        speaker = first.speaker
        turns: deque[tuple[float, float]] = deque()  # committed, awaiting their item id
        times: dict[str, tuple[float, float]] = {}  # item id -> (t_start, t_end)
        texts: dict[str, str] = {}
        state = {"start": None, "clock": first.t, "open": 0}

        def event(item: str, text: str, final: bool) -> TranscriptEvent:
            start = state["clock"] if state["start"] is None else state["start"]
            t0, t1 = times.get(item, (start, state["clock"]))
            return TranscriptEvent(
                id=f"live:{speaker}:{item}", t_start=t0, t_end=t1, speaker=speaker,
                text=text, is_final=final, source="live",
            )  # fmt: skip

        headers = {"Authorization": f"Bearer {self.key}"}
        async with connect(self.url, additional_headers=headers, open_timeout=10) as ws:
            await ws.send(json.dumps(self.session()))
            sender = asyncio.create_task(self._send(ws, first, audio, turns, state))
            recv: asyncio.Future | None = None
            try:
                while not (sender.done() and state["open"] <= 0):
                    recv = recv or asyncio.ensure_future(ws.recv())
                    if sender.done():
                        sender.result()  # raise if the audio side failed
                        done, _ = await asyncio.wait({recv}, timeout=DRAIN_S)
                        if not done:
                            log.warning("%s: %d final(s) never arrived", speaker, state["open"])
                            break
                    else:
                        done, _ = await asyncio.wait({recv, sender}, return_when="FIRST_COMPLETED")
                        if recv not in done:
                            continue
                    raw, recv = recv.result(), None
                    m = json.loads(raw)
                    match m.get("type"):
                        case "input_audio_buffer.committed":
                            if turns:
                                times[m["item_id"]] = turns.popleft()
                        case "conversation.item.input_audio_transcription.delta":
                            item = m["item_id"]
                            texts[item] = texts.get(item, "") + m.get("delta", "")
                            if texts[item].strip():
                                yield event(item, texts[item].strip(), False)
                        case "conversation.item.input_audio_transcription.completed":
                            item = m["item_id"]
                            state["open"] -= 1
                            text = m.get("transcript", "").strip()
                            if text:
                                yield event(item, text, True)
                            texts.pop(item, None)
                            times.pop(item, None)
                        case "conversation.item.input_audio_transcription.failed":
                            state["open"] -= 1
                            log.warning("%s: transcription failed: %s", speaker, m.get("error"))
                        case "error":
                            log.warning("%s: OpenAI STT error: %s", speaker, m.get("error"))
            finally:
                for t in (sender, recv):
                    if t:
                        t.cancel()
                await asyncio.gather(*(t for t in (sender, recv) if t), return_exceptions=True)

    async def _send(self, ws, first: AudioFrame, audio, turns, state) -> None:
        """Pump audio, run the VAD, commit each turn. Runs as a task beside the receiver."""
        resample = Resampler()
        preroll: deque[AudioFrame] = deque()
        last_voice = speech_s = 0.0

        async def append(f: AudioFrame) -> None:
            data = base64.b64encode(resample(f.pcm)).decode()
            await ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": data}))

        async def end_turn() -> None:
            if speech_s >= MIN_SPEECH_S:
                turns.append((state["start"], last_voice))
                state["open"] += 1
                await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
            else:
                await ws.send(json.dumps({"type": "input_audio_buffer.clear"}))
            state["start"] = None

        async def frames():
            yield first
            async for f in audio:
                yield f

        async for f in frames():
            dur = len(f.pcm) / 2 / SAMPLE_RATE
            state["clock"] = end = f.t + dur
            loud = voiced(f.pcm)
            if state["start"] is None:
                if not loud:
                    preroll.append(f)
                    while preroll and end - preroll[0].t > PREROLL_S:
                        preroll.popleft()
                    continue
                state["start"], speech_s = f.t, 0.0
                while preroll:
                    await append(preroll.popleft())
            await append(f)
            if loud:
                last_voice, speech_s = end, speech_s + dur
            if end - last_voice >= self.silence_s or end - state["start"] >= MAX_TURN_S:
                await end_turn()
        if state["start"] is not None:
            await end_turn()
        # ponytail: a session expires (OpenAI sets expires_at, about an hour); a longer
        # stream then errors out. Reconnect on expiry if calls run that long.
