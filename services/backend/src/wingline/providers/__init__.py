# SPDX-License-Identifier: AGPL-3.0-or-later
"""Swappable provider interfaces (PRD F2, F10; SPEC §1-2; decisions D6, D7).

Everything after a TranscriptSource sees only TranscriptEvents, which is what makes
replay a faithful test of live. Pick an implementation with WINGLINE_<KIND>=<name>.
"""

import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from wingline.contracts import TranscriptEvent

SAMPLE_RATE = 16_000  # audio frames are 16 kHz mono signed 16-bit little-endian PCM


@dataclass(frozen=True)
class AudioFrame:
    speaker: str  # "me" (mic) or "them" (system audio)
    t: float  # seconds from call start, at the frame's first sample
    pcm: bytes


class TranscriptSource(Protocol):
    def events(self) -> AsyncIterator[TranscriptEvent]: ...


class STT(Protocol):
    def transcribe(self, audio: AsyncIterator[AudioFrame]) -> AsyncIterator[TranscriptEvent]: ...


class LLM(Protocol):
    """Streams text. One instance per role, provider("llm", role="detect" | "answer"), so
    each role picks its own model. Structured answers ride on the text as tagged lines
    (providers/llm_format.py), which keeps this interface the same for every backend."""

    def stream(self, *, system: str, prompt: str, max_tokens: int) -> AsyncIterator[str]: ...


class Embedding(Protocol):
    name: str  # recorded in the index, so a model change forces a re-embed
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...  # may add a model's query prefix


def _registry() -> dict[str, dict[str, type]]:
    from wingline.providers import llm_anthropic, llm_openai, local, stub

    return {
        "stt": {"stub": stub.StubSTT},
        "llm": {
            "stub": stub.StubLLM,
            "anthropic": llm_anthropic.AnthropicLLM,
            "openai_compat": llm_openai.OpenAICompatLLM,
        },
        "embedding": {"stub": stub.StubEmbedding, "local": local.LocalEmbedding},
    }


DEFAULTS = {"embedding": "local"}  # everything else defaults to "stub"


def provider(kind: str, **kwargs):
    """Build the provider for `kind` named by WINGLINE_<KIND> (see DEFAULTS).

    LLMs take role="detect" or role="answer" (default "answer").
    """
    name = os.environ.get(f"WINGLINE_{kind.upper()}", DEFAULTS.get(kind, "stub"))
    options = _registry()[kind]
    if name not in options:
        raise ValueError(f"WINGLINE_{kind.upper()}={name!r}; choose one of {sorted(options)}")
    return options[name](**kwargs)
