# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deterministic stand-ins so the pipeline and tests run with no keys or audio."""

import hashlib
import math
from collections.abc import AsyncIterator

from wingline.contracts import TranscriptEvent
from wingline.providers import AudioFrame


class StubSource:
    def __init__(self, events: list[TranscriptEvent]) -> None:
        self._events = events

    async def events(self) -> AsyncIterator[TranscriptEvent]:
        for e in self._events:
            yield e


class StubSTT:
    """Drains the audio and emits a scripted transcript."""

    def __init__(self, script: list[TranscriptEvent] | None = None) -> None:
        self._script = script or []

    async def transcribe(self, audio: AsyncIterator[AudioFrame]) -> AsyncIterator[TranscriptEvent]:
        async for _ in audio:
            pass
        for e in self._script:
            yield e


class StubLLM:
    """Streams a fixed reply in small pieces."""

    def __init__(self, reply: str = "stub reply", role: str = "answer") -> None:
        self._reply = reply

    async def stream(self, *, system: str, prompt: str, max_tokens: int) -> AsyncIterator[str]:
        for i in range(0, len(self._reply), 4):
            yield self._reply[i : i + 4]


class StubEmbedding:
    """Unit vectors derived from a hash: equal texts embed equally, nothing more."""

    name = "stub"
    dim = 8

    def embed_query(self, text: str) -> list[float]:
        return self.embed([text])[0]

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [b - 127.5 for b in hashlib.sha256(t.encode()).digest()[: self.dim]]
            n = math.sqrt(sum(x * x for x in v))
            out.append([x / n for x in v])
        return out
