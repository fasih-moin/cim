"""The Anthropic model client, offline: the SDK talks to a mock transport, never the API."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anthropic
import anyio
import httpx2
import pytest

from cim.worker.model import (
    FALLBACK_BETA,
    MAX_TOKENS,
    AnthropicModelClient,
    ModelError,
    ModelRequest,
    ScriptedModelClient,
    answer,
    echoable,
)

TOOLS = [
    {
        "name": "mcp__fs__echo",
        "description": "Echo the text back",
        "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}},
    }
]
REQUEST = ModelRequest("system prompt", TOOLS, [{"role": "user", "content": "hi"}])


def _message(**fields: Any) -> dict[str, Any]:
    message: dict[str, Any] = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": [{"type": "text", "text": "hello"}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }
    message.update(fields)
    return message


def _client(
    respond: Callable[[httpx2.Request], httpx2.Response], seen: list[httpx2.Request]
) -> anthropic.AsyncAnthropic:
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return respond(request)

    return anthropic.AsyncAnthropic(
        api_key="test-key-not-real",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )


def _create(model: AnthropicModelClient, request: ModelRequest = REQUEST) -> Any:
    async def body() -> Any:
        return await model.create(request)

    return anyio.run(body)


def test_the_request_is_the_one_decided_for_the_worker() -> None:
    seen: list[httpx2.Request] = []
    reply_body = _message(
        model="claude-sonnet-5",  # a fallback model answered
        content=[
            {"type": "fallback", "from": {"model": "claude-sonnet-5-5"}, "to": {"model": "x"}},
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "tool_use", "id": "toolu_1", "name": "mcp__fs__echo", "input": {"t": 1}},
        ],
        stop_reason="tool_use",
        usage={
            "input_tokens": 10,
            "cache_creation_input_tokens": 200,
            "cache_read_input_tokens": 300,
            "output_tokens": 40,
        },
    )
    client = _client(lambda _r: httpx2.Response(200, json=reply_body), seen)
    reply = _create(AnthropicModelClient(client=client))

    sent = json.loads(seen[0].content)
    assert seen[0].url.path == "/v1/messages"
    assert FALLBACK_BETA in seen[0].headers["anthropic-beta"]
    assert sent["model"] == "claude-sonnet-5-5" and sent["max_tokens"] == MAX_TOKENS
    assert sent["output_config"] == {"effort": "low"}
    assert sent["tool_choice"] == {"type": "auto"} and sent["tools"] == TOOLS
    assert sent["fallbacks"] == "default"
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert sent["system"] == "system prompt" and sent["messages"] == REQUEST.messages
    assert "thinking" not in sent and "stream" not in sent

    assert (reply.model, reply.stop_reason) == ("claude-sonnet-5", "tool_use")
    assert (reply.input_tokens, reply.cache_read_tokens, reply.output_tokens) == (510, 300, 40)
    assert reply.content[0] == {
        "type": "fallback",
        "from": {"model": "claude-sonnet-5-5"},  # the wire name, ready to be sent back
        "to": {"model": "x"},
    }
    assert reply.content[1] == {"type": "thinking", "thinking": "", "signature": "sig"}
    assert reply.tool_uses == [
        {"type": "tool_use", "id": "toolu_1", "name": "mcp__fs__echo", "input": {"t": 1}}
    ]


def test_without_fallbacks_or_tools_nothing_extra_is_sent() -> None:
    seen: list[httpx2.Request] = []
    client = _client(lambda _r: httpx2.Response(200, json=_message()), seen)
    model = AnthropicModelClient(client=client, effort="medium", fallbacks=False)
    reply = _create(model, ModelRequest("s", [], [{"role": "user", "content": "hi"}]))
    sent = json.loads(seen[0].content)
    assert "fallbacks" not in sent and "tools" not in sent and "tool_choice" not in sent
    assert FALLBACK_BETA not in seen[0].headers.get("anthropic-beta", "")
    assert sent["output_config"] == {"effort": "medium"}
    assert (reply.text, reply.stop_reason, reply.refusal_category) == ("hello", "end_turn", None)


def test_a_refusal_carries_its_category() -> None:
    declined = _message(
        content=[],
        stop_reason="refusal",
        stop_details={"type": "refusal", "category": "cyber", "explanation": "declined"},
    )
    client = _client(lambda _r: httpx2.Response(200, json=declined), [])
    reply = _create(AnthropicModelClient(client=client))
    assert (reply.stop_reason, reply.refusal_category, reply.content) == ("refusal", "cyber", [])


def _error(status: int) -> httpx2.Response:
    body = {"type": "error", "error": {"type": "error", "message": f"status {status}"}}
    return httpx2.Response(status, json=body)


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (401, "refused the credentials"),
        (403, "not allowed to use claude-sonnet-5-5"),
        (404, "model claude-sonnet-5-5 not found"),
        (429, "rate limited"),
        (400, "Claude API error 400"),
        (529, "Claude API error 529"),
    ],
)
def test_api_errors_are_model_errors(status: int, message: str) -> None:
    client = _client(lambda _r: _error(status), [])
    with pytest.raises(ModelError, match=message):
        _create(AnthropicModelClient(client=client))


def test_a_network_failure_is_a_model_error() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    client = _client(refuse, [])
    with pytest.raises(ModelError, match="cannot reach the Claude API"):
        _create(AnthropicModelClient(client=client))


def test_no_credentials_says_how_to_sign_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_PROFILE",
        "ANTHROPIC_FEDERATION_RULE_ID",
        "ANTHROPIC_IDENTITY_TOKEN",
        "ANTHROPIC_IDENTITY_TOKEN_FILE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # no `ant auth login` profile here
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    seen: list[httpx2.Request] = []
    unsigned = anthropic.AsyncAnthropic(
        max_retries=0,
        http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(lambda r: seen.append(r) or _error(401))
        ),
    )
    with pytest.raises(ModelError, match="ant auth login"):
        _create(AnthropicModelClient(client=unsigned))
    assert seen == []  # nothing was sent


def test_other_type_errors_are_not_mistaken_for_missing_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = AnthropicModelClient(
        model="claude-sonnet-5-5", effort="high", client=_client(lambda _r: _error(500), [])
    )
    assert (model.model, model.effort) == ("claude-sonnet-5-5", "high")

    async def broken(**_arguments: Any) -> Any:
        raise TypeError("an unexpected keyword argument")

    monkeypatch.setattr(model._client.beta.messages, "create", broken)
    with pytest.raises(TypeError, match="unexpected keyword"):
        _create(model)


def test_an_unknown_effort_is_refused() -> None:
    with pytest.raises(ValueError, match="effort must be one of"):
        AnthropicModelClient(effort="extreme", client=_client(lambda _r: _error(500), []))  # type: ignore[arg-type]


def test_after_a_fallback_only_text_is_kept_from_the_declined_model() -> None:
    blocks = [
        {"type": "thinking", "thinking": "", "signature": "a"},
        {"type": "text", "text": "partial"},
        {"type": "tool_use", "id": "t1", "name": "x", "input": {}},
        {"type": "fallback", "from": {"model": "a"}, "to": {"model": "b"}},
        {"type": "thinking", "thinking": "", "signature": "b"},
        {"type": "tool_use", "id": "t2", "name": "x", "input": {}},
    ]
    assert [b["type"] for b in echoable(blocks)] == [
        "text",
        "fallback",
        "thinking",
        "tool_use",
    ]
    assert echoable(blocks[4:]) == blocks[4:]  # no fallback: unchanged


def test_the_scripted_model_keeps_copies_and_runs_out() -> None:
    async def body() -> None:
        model = ScriptedModelClient([answer("one"), lambda request: answer(request.system)])
        request = ModelRequest("sys", [], [{"role": "user", "content": "hi"}])
        assert (await model.create(request)).text == "one"
        request.messages.append({"role": "user", "content": "changed later"})
        assert (await model.create(request)).text == "sys"
        assert len(model.requests[0].messages) == 1  # a copy, as it was sent
        with pytest.raises(ModelError, match="no more replies"):
            await model.create(request)

    anyio.run(body)
