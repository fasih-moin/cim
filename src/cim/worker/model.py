"""The worker's model: one Messages API request per turn (design §8).

**Request** (`AnthropicModelClient`), as decided for the worker:
- `claude-sonnet-5-5` at `output_config.effort = "low"` (configurable). `thinking` is left out,
  so the model thinks adaptively; this model refuses `{"type": "disabled"}`.
- `tool_choice` is `auto`: this model refuses a forced choice. Only the broker's tools are
  offered; there are no server tools.
- `max_tokens` 16,000, not streamed.
- Prompt caching on (`cache_control` at the top level): the stable system prompt and tool list,
  then the conversation so far, are read from the cache on the next turn.
- Server-side refusal fallbacks on by default (decision D8): `fallbacks: "default"` under the
  `server-side-fallback-2026-07-01` beta re-runs a declined request on a fallback model in
  the same call. The reply names the model that answered.

**Credentials** come from the zero-argument client: an `ant auth login` profile or
`ANTHROPIC_API_KEY`. CIM never reads, logs or stores them.

**Replies** (`ModelReply`) carry the content blocks in wire form, to be sent back unchanged,
and the usage: `input_tokens` counts every input token the model read (new, written to the
cache, or read from it), and `cache_read_tokens` how many of those came from the cache.
"""

from __future__ import annotations

import copy
import itertools
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import anthropic

MODEL = "claude-sonnet-5-5"
EFFORT = "low"
MAX_TOKENS = 16_000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
NO_CREDENTIALS = "Could not resolve authentication method"

Effort = Literal["low", "medium", "high", "xhigh", "max"]
EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")


class ModelError(RuntimeError):
    """The model could not be asked: credentials, the network, or an API error. Never secret."""


@dataclass(frozen=True)
class ModelRequest:
    """One turn's request: the stable prefix (system, tools) and the conversation so far."""

    system: str
    tools: list[dict[str, Any]]
    messages: list[dict[str, Any]]


@dataclass(frozen=True)
class ModelReply:
    """One turn's reply."""

    model: str  # the model that answered: a fallback may differ from the one asked
    stop_reason: str
    content: list[dict[str, Any]]  # wire-form blocks, sent back unchanged
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    refusal_category: str | None = None

    @property
    def tool_uses(self) -> list[dict[str, Any]]:
        return [block for block in self.content if block.get("type") == "tool_use"]

    @property
    def text(self) -> str:
        return "\n".join(
            str(block.get("text", "")) for block in self.content if block.get("type") == "text"
        ).strip()


class ModelClient(Protocol):
    """What the worker loop needs from a model."""

    @property
    def model(self) -> str: ...

    @property
    def effort(self) -> str: ...

    async def create(self, request: ModelRequest) -> ModelReply: ...


class AnthropicModelClient:
    """The real model, through the Anthropic SDK."""

    def __init__(
        self,
        *,
        model: str = MODEL,
        effort: Effort = "low",
        fallbacks: bool = True,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        if effort not in EFFORTS:
            raise ValueError(f"effort must be one of {', '.join(EFFORTS)}")
        self._model = model
        self._effort = effort
        self.fallbacks = fallbacks
        self._client = client or anthropic.AsyncAnthropic()

    @property
    def model(self) -> str:
        return self._model

    @property
    def effort(self) -> str:
        return self._effort

    def arguments(self, request: ModelRequest) -> dict[str, Any]:
        """The keyword arguments of `beta.messages.create` for `request`."""
        arguments: dict[str, Any] = {
            "model": self._model,
            "max_tokens": MAX_TOKENS,
            "system": request.system,
            "messages": request.messages,
            "output_config": {"effort": self._effort},
            "cache_control": {"type": "ephemeral"},
        }
        if request.tools:  # a tool_choice without tools is refused
            arguments["tools"] = request.tools
            arguments["tool_choice"] = {"type": "auto"}
        if self.fallbacks:
            arguments["betas"] = [FALLBACK_BETA]
            arguments["fallbacks"] = "default"
        return arguments

    async def create(self, request: ModelRequest) -> ModelReply:
        try:
            message = await self._client.beta.messages.create(**self.arguments(request))
        except anthropic.AuthenticationError:
            raise ModelError(
                "the Claude API refused the credentials: run `ant auth login` "
                "or set ANTHROPIC_API_KEY"
            ) from None
        except anthropic.PermissionDeniedError as exc:
            raise ModelError(f"not allowed to use {self._model}: {exc.message}") from None
        except anthropic.NotFoundError as exc:
            raise ModelError(f"model {self._model} not found: {exc.message}") from None
        except anthropic.RateLimitError:
            raise ModelError("rate limited by the Claude API, after the SDK's retries") from None
        except anthropic.APIStatusError as exc:
            raise ModelError(f"Claude API error {exc.status_code}: {exc.message}") from None
        except anthropic.APIConnectionError as exc:
            raise ModelError(f"cannot reach the Claude API: {exc}") from None
        except TypeError as exc:  # the SDK's way of saying no credentials were found
            if NO_CREDENTIALS not in str(exc):
                raise
            raise ModelError(
                "no Claude API credentials: run `ant auth login` or set ANTHROPIC_API_KEY"
            ) from None
        return reply_from(message)


def reply_from(message: Any) -> ModelReply:
    """A `BetaMessage` as a `ModelReply`."""
    usage = message.usage
    read = usage.cache_read_input_tokens or 0
    written = usage.cache_creation_input_tokens or 0
    details = message.stop_details
    return ModelReply(
        model=str(message.model),
        stop_reason=str(message.stop_reason or "none"),
        content=echoable([block.to_dict(mode="json") for block in message.content]),
        input_tokens=usage.input_tokens + written + read,
        output_tokens=usage.output_tokens,
        cache_read_tokens=read,
        refusal_category=getattr(details, "category", None) if details is not None else None,
    )


def echoable(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`blocks` as they may be sent back after a fallback inside the reply.

    Before the last `fallback` block, only text and the `fallback` blocks themselves are kept:
    the declined model's thinking and tool calls are not part of the conversation. A
    non-streamed reply leaves the declined part out already, so this rarely changes anything.
    """
    boundary = max((i for i, b in enumerate(blocks) if b.get("type") == "fallback"), default=-1)
    return [
        block
        for i, block in enumerate(blocks)
        if i >= boundary or block.get("type") in ("text", "fallback")
    ]


# ------------------------------------------------------------------------------- scripted

Step = ModelReply | Callable[[ModelRequest], ModelReply]
_TOOL_USE_IDS = itertools.count(1)  # unique across a script, as the API's ids are


@dataclass
class ScriptedModelClient:
    """A deterministic model for tests and CI: it replies from a script and never calls the API.

    Each step is a reply, or a function of the request that returns one. Every request is
    kept (a deep copy), so a test can check exactly what the model was offered.
    """

    script: Sequence[Step]
    model: str = "scripted"
    effort: str = "low"
    requests: list[ModelRequest] = field(default_factory=list)

    async def create(self, request: ModelRequest) -> ModelReply:
        if len(self.requests) >= len(self.script):
            raise ModelError("the script has no more replies")
        step = self.script[len(self.requests)]
        self.requests.append(copy.deepcopy(request))
        return step(request) if callable(step) else step


def tool_calls(*calls: tuple[str, dict[str, Any]], model: str = "scripted") -> ModelReply:
    """A reply that calls `calls` (name, input) in order."""
    content: list[dict[str, Any]] = [
        {"type": "tool_use", "id": f"toolu_{next(_TOOL_USE_IDS):06d}", "name": name, "input": args}
        for name, args in calls
    ]
    return ModelReply(
        model, "tool_use", content, input_tokens=100, output_tokens=20, cache_read_tokens=60
    )


def answer(text: str, *, model: str = "scripted") -> ModelReply:
    """A final reply."""
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    return ModelReply(model, "end_turn", content, input_tokens=120, output_tokens=30)


def refusal(category: str | None, *, model: str = "scripted") -> ModelReply:
    """A declined reply."""
    return ModelReply(model, "refusal", [], input_tokens=50, refusal_category=category)
