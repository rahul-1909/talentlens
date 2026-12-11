"""LLM providers behind one small interface.

Each provider turns a (system, user, schema) request into a validated Pydantic object
plus token usage. Provider SDKs handle transport retries; the gateway adds circuit
breaking, fallback, budgets, caching and concurrency limits on top.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Base class. `transient=True` means retrying later or on another model may succeed."""

    def __init__(self, message: str, transient: bool = True):
        super().__init__(message)
        self.transient = transient


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


class Provider(Protocol):
    name: str

    def complete(
        self, *, model: str, system: str, user: str, schema: type[T], max_tokens: int
    ) -> tuple[T, Usage]: ...


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str | None, timeout_s: float, max_retries: int):
        import anthropic

        self._anthropic = anthropic
        # Zero-arg resolution also picks up ANTHROPIC_API_KEY or an `ant auth login` profile.
        kwargs = {"timeout": timeout_s, "max_retries": max_retries}
        self._client = (
            anthropic.Anthropic(api_key=api_key, **kwargs)
            if api_key
            else anthropic.Anthropic(**kwargs)
        )

    def complete(self, *, model, system, user, schema, max_tokens):
        a = self._anthropic
        try:
            response = self._client.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
            )
        except (a.RateLimitError, a.APITimeoutError, a.APIConnectionError) as exc:
            raise LLMError(f"anthropic transient: {type(exc).__name__}") from exc
        except a.APIStatusError as exc:
            raise LLMError(
                f"anthropic {exc.status_code}", transient=exc.status_code >= 500
            ) from exc
        if response.stop_reason == "refusal":
            raise LLMError("model declined the request", transient=False)
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise LLMError("incomplete structured output", transient=True)
        usage = Usage(response.usage.input_tokens, response.usage.output_tokens)
        return response.parsed_output, usage


class FakeProvider:
    """Deterministic provider for tests and offline demos. Never used in production."""

    name = "fake"

    def __init__(self, responder=None, fail_times: int = 0):
        self.responder = responder
        self.fail_times = fail_times
        self.calls = 0

    def complete(self, *, model, system, user, schema, max_tokens):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise LLMError("simulated outage")
        if self.responder is None:
            raise LLMError("no responder configured", transient=False)
        return self.responder(user, schema), Usage(len(user) // 4, 200)
