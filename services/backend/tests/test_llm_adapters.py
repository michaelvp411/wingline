# SPDX-License-Identifier: AGPL-3.0-or-later
"""LLM adapters (issue #13). No network: both adapters stream from canned SSE bodies
through a mock HTTP transport. tests/fixtures/anthropic_stream.sse is a real response
body recorded from claude-haiku-5-5 (body only: no request or headers, so no key).
Set WINGLINE_LIVE_TESTS=1 to also make one tiny real call.
"""

import asyncio
import json
import os
from pathlib import Path

import anthropic
import httpx2
import pytest

from wingline.env import load_env
from wingline.providers import llm_anthropic, provider
from wingline.providers.llm_anthropic import AnthropicLLM
from wingline.providers.llm_format import fields, parse_line, split_cite
from wingline.providers.llm_openai import OpenAICompatLLM
from wingline.providers.stub import StubLLM

FIXTURES = Path(__file__).parent / "fixtures"


async def _collect(it):
    return [x async for x in it]


def _sse_transport(body: bytes, seen: list, status: int = 200) -> httpx2.MockTransport:
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(status, content=body, headers={"content-type": "text/event-stream"})

    return httpx2.MockTransport(handler)


@pytest.fixture
def no_llm_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("WINGLINE_LLM") or k == "ANTHROPIC_API_KEY":
            monkeypatch.delenv(k)


def test_anthropic_streams_recorded_response(no_llm_env, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    seen: list = []
    body = (FIXTURES / "anthropic_stream.sse").read_bytes()
    client = anthropic.DefaultAsyncHttpxClient(transport=_sse_transport(body, seen))
    llm = AnthropicLLM(role="answer", http_client=client)
    before = llm_anthropic.USAGE["claude-haiku-5-5", "output"]
    pieces = asyncio.run(_collect(llm.stream(system="s", prompt="p", max_tokens=50)))
    text = "".join(pieces)
    assert len(pieces) > 1
    assert llm_anthropic.USAGE["claude-haiku-5-5", "output"] > before  # the eval's cost line
    assert text.startswith("HEADLINE:")
    sent = json.loads(seen[0].content)
    assert sent["model"] == "claude-haiku-5-5" and sent["stream"] is True
    assert sent["thinking"] == {"type": "disabled"} and sent["system"] == "s"


def test_anthropic_model_per_role_from_env(no_llm_env, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("WINGLINE_LLM_ANSWER_MODEL", "claude-opus-5-5")
    assert AnthropicLLM(role="answer").model == "claude-opus-5-5"
    assert AnthropicLLM(role="detect").model == "claude-haiku-5-5"
    assert AnthropicLLM(role="answer")._extra == {"output_config": {"effort": "low"}}  # opus
    assert AnthropicLLM(role="detect")._extra == {"thinking": {"type": "disabled"}}
    monkeypatch.setenv("WINGLINE_LLM_ANSWER_MODEL", "claude-sonnet-5-5")
    assert AnthropicLLM(role="answer")._extra == {"thinking": {"type": "between_tools"}}


def test_anthropic_missing_key(no_llm_env) -> None:
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY is not set.*\\.env"):
        AnthropicLLM()


OPENAI_SSE = (
    b"".join(
        b"data: " + json.dumps(c).encode() + b"\n\n"
        for c in [
            {"choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}}]},
            {"choices": [{"index": 0, "delta": {"content": "HEADLINE: Yes"}}]},
            {"choices": [{"index": 0, "delta": {"content": ", it does.\nEVID"}}]},
            {"choices": [{"index": 0, "delta": {"content": "ENCE: strong"}}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"completion_tokens": 9}},  # some servers send this
        ]
    )
    + b": keep-alive comment\n\ndata: [DONE]\n\n"
)


def test_openai_compat_streams(no_llm_env, monkeypatch) -> None:
    monkeypatch.setenv("WINGLINE_LLM_ANSWER_MODEL", "qwen3:8b")
    monkeypatch.setenv("WINGLINE_LLM_BASE_URL", "http://127.0.0.1:1234/v1/")
    monkeypatch.setenv("WINGLINE_LLM_API_KEY", "local-key")
    seen: list = []
    llm = OpenAICompatLLM(transport=_sse_transport(OPENAI_SSE, seen))
    text = "".join(asyncio.run(_collect(llm.stream(system="s", prompt="p", max_tokens=50))))
    assert text == "HEADLINE: Yes, it does.\nEVIDENCE: strong"
    req = seen[0]
    assert str(req.url) == "http://127.0.0.1:1234/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer local-key"
    sent = json.loads(req.content)
    assert sent["model"] == "qwen3:8b" and sent["stream"] is True
    assert sent["messages"][0] == {"role": "system", "content": "s"}


def test_openai_compat_http_error(no_llm_env, monkeypatch) -> None:
    monkeypatch.setenv("WINGLINE_LLM_DETECT_MODEL", "m")
    llm = OpenAICompatLLM(role="detect", transport=_sse_transport(b"model not found", [], 404))
    with pytest.raises(RuntimeError, match="404: model not found"):
        asyncio.run(_collect(llm.stream(system="s", prompt="p", max_tokens=5)))


def test_openai_compat_needs_model(no_llm_env) -> None:
    with pytest.raises(RuntimeError, match="WINGLINE_LLM_ANSWER_MODEL"):
        OpenAICompatLLM()


def test_selection_is_config_only(no_llm_env, monkeypatch) -> None:
    assert isinstance(provider("llm", role="detect"), StubLLM)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("WINGLINE_LLM", "anthropic")
    assert isinstance(provider("llm", role="detect"), AnthropicLLM)
    monkeypatch.setenv("WINGLINE_LLM", "openai_compat")
    monkeypatch.setenv("WINGLINE_LLM_DETECT_MODEL", "m")
    assert isinstance(provider("llm", role="detect"), OpenAICompatLLM)


def test_fields_from_split_stream() -> None:
    parts = [
        "**HEADLINE:** Yes, a",
        "ny OIDC provider.\n",
        "EVIDENCE: strong\nnoise\n- BUL",
        "LET: Okta works.\nCITE: abc123 | Okta is an identity provider\nFOLLOWUP: Which IdP?",
    ]

    async def pieces():
        for p in parts:
            yield p

    got = asyncio.run(_collect(fields(pieces())))
    assert got == [
        ("headline", "Yes, any OIDC provider."),
        ("evidence", "strong"),
        ("bullet", "Okta works."),
        ("cite", "abc123 | Okta is an identity provider"),
        ("followup", "Which IdP?"),
    ]


def test_parse_and_split_cite() -> None:
    assert parse_line("Here is the answer:") is None
    assert parse_line("CITE: [abc] | a | b") == ("cite", "[abc] | a | b")
    assert split_cite("[abc] | a | b") == ("abc", "a | b")
    assert split_cite("abc") == ("abc", None)


def test_load_env_does_not_override(tmp_path, monkeypatch) -> None:
    f = tmp_path / ".env"
    f.write_text('# c\nWL_T_A=from_file\nexport WL_T_B="quoted"\nWL_T_C=x=y\n\nbad\n')
    monkeypatch.setenv("WL_T_A", "from_env")
    for k in ("WL_T_B", "WL_T_C"):
        monkeypatch.delenv(k, raising=False)
    load_env(f)
    assert os.environ["WL_T_A"] == "from_env"
    assert os.environ["WL_T_B"] == "quoted" and os.environ["WL_T_C"] == "x=y"
    for k in ("WL_T_B", "WL_T_C"):
        monkeypatch.delenv(k)
    load_env(tmp_path / "missing")  # no file is fine


@pytest.mark.skipif(os.environ.get("WINGLINE_LIVE_TESTS") != "1", reason="WINGLINE_LIVE_TESTS=1")
def test_live_anthropic_tiny_call() -> None:
    load_env()
    llm = AnthropicLLM(role="detect")
    text = "".join(
        asyncio.run(
            _collect(llm.stream(system="Reply with one word.", prompt="Say OK.", max_tokens=5))
        )  # fmt: skip
    )
    assert text.strip()
