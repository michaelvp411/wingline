# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anthropic LLM adapter: streams text from the Messages API (decisions D7, D18).

One instance per role. The model comes from WINGLINE_LLM_<ROLE>_MODEL, defaulting to the
tier S4 picked for that role. The key comes from ANTHROPIC_API_KEY, which the backend
loads from the repo-root .env at startup.
"""

import os
from collections import Counter
from collections.abc import AsyncIterator

import anthropic

DEFAULT_MODELS = {"detect": "claude-haiku-5-5", "answer": "claude-haiku-5-5"}  # S4, D18

# Thinking settings per S4 (D18). Answers: thinking off where the model allows it, since
# adaptive thinking at effort low sometimes thinks first (Haiku TTFT p95 2.1s vs 0.7s off).
# Haiku 5.5 takes "disabled"; Sonnet 5.5 rejects that and takes "between_tools"; Opus 5.5
# can't turn thinking off, so it gets effort low. Detection: thinking off too. S4's tiny
# prompt measured effort low faster, but the real detector prompt (D20) makes effort low
# think first (p50 0.83s vs 0.61s off), so both roles share the same setting.
_NO_THINKING = {
    "claude-haiku-5-5": {"thinking": {"type": "disabled"}},
    "claude-sonnet-5-5": {"thinking": {"type": "between_tools"}},
}
# Tokens used per (model, "input" | "output") in this process; the eval reports cost from it.
USAGE: Counter[tuple[str, str]] = Counter()

_LOW_EFFORT = {"output_config": {"effort": "low"}}
# ponytail: tuned for the 5.5 tier only; an older model (Haiku 4.5 rejects `effort`) needs
# its own entry above when someone configures one.


class AnthropicLLM:
    def __init__(self, role: str = "answer", http_client=None) -> None:
        self.model = os.environ.get(f"WINGLINE_LLM_{role.upper()}_MODEL", DEFAULT_MODELS[role])
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Put ANTHROPIC_API_KEY=... in the .env at the "
                "repo root (see .env.example), or set WINGLINE_LLM=stub or openai_compat."
            )
        # One retry: a second failure is better shown as an error than waited out mid-call.
        self._client = anthropic.AsyncAnthropic(api_key=key, max_retries=1, http_client=http_client)
        self._extra = _NO_THINKING.get(self.model, _LOW_EFFORT)

    async def stream(self, *, system: str, prompt: str, max_tokens: int) -> AsyncIterator[str]:
        # ponytail: a refusal (stop_reason "refusal") just ends the stream early, and the
        # answer service abstains on the missing citations; no server-side fallback model.
        # Add `fallbacks` if refusals ever show up in eval or call logs.
        async with self._client.messages.stream(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            **self._extra,
        ) as s:
            async for text in s.text_stream:
                yield text
            u = (await s.get_final_message()).usage
            USAGE[self.model, "input"] += u.input_tokens
            USAGE[self.model, "output"] += u.output_tokens
