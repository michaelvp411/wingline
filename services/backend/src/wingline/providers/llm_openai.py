# SPDX-License-Identifier: AGPL-3.0-or-later
"""OpenAI-compatible LLM adapter: Ollama, LM Studio, vLLM, or any /v1/chat/completions
endpoint (decision D7). A local LLM is a config change:

    WINGLINE_LLM=openai_compat
    WINGLINE_LLM_BASE_URL=http://localhost:11434/v1   # Ollama; LM Studio is :1234/v1
    WINGLINE_LLM_DETECT_MODEL=...  WINGLINE_LLM_ANSWER_MODEL=...
    WINGLINE_LLM_API_KEY=...                          # only if the server wants one
"""

import json
import os
from collections.abc import AsyncIterator

import httpx2

DEFAULT_BASE_URL = "http://localhost:11434/v1"


class OpenAICompatLLM:
    def __init__(self, role: str = "answer", transport=None) -> None:
        var = f"WINGLINE_LLM_{role.upper()}_MODEL"
        self.model = os.environ.get(var, "")
        if not self.model:
            raise RuntimeError(f"{var} is not set; name the model your server serves")
        base = os.environ.get("WINGLINE_LLM_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
        self._url = f"{base}/chat/completions"
        key = os.environ.get("WINGLINE_LLM_API_KEY")
        self._headers = {"Authorization": f"Bearer {key}"} if key else {}
        self._transport = transport
        # Local models can take a while to load on first use, hence the long read timeout.
        self._timeout = httpx2.Timeout(120.0, connect=5.0)

    async def stream(self, *, system: str, prompt: str, max_tokens: int) -> AsyncIterator[str]:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "stream": True,
        }
        # ponytail: a new client (and connection) per call; fine for a localhost server.
        # Keep one client on the instance if a remote endpoint's TLS setup shows in timings.
        async with (
            httpx2.AsyncClient(transport=self._transport, timeout=self._timeout) as client,
            client.stream("POST", self._url, json=body, headers=self._headers) as r,
        ):
            if r.status_code != 200:
                detail = (await r.aread()).decode(errors="replace")[:500]
                raise RuntimeError(f"{self._url} returned {r.status_code}: {detail}")
            async for line in r.aiter_lines():
                data = line.removeprefix("data:").strip()
                if not line.startswith("data:") or not data:
                    continue
                if data == "[DONE]":
                    return
                choices = json.loads(data).get("choices") or [{}]
                if text := (choices[0].get("delta") or {}).get("content"):
                    yield text
