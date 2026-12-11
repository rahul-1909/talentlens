"""LLM gateway: the only path from TalentLens to any model.

Centralising this gives one place for:
- circuit breaking (stop hammering a failing provider) and fallback to a second model
- per-org budget enforcement and token/cost accounting
- response caching keyed by content hash (same resume + job + prompt = same answer, no cost)
- a concurrency cap that keeps a 500-resume batch under provider rate limits
- metrics and logs for every call (latency, tokens, cost, outcome), never the prompt text
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import TypeVar

from pydantic import BaseModel

from talentlens.config import Settings, get_settings
from talentlens.llm.providers import LLMError, Provider, Usage
from talentlens.observability import metrics
from talentlens.observability.tracing import span

log = logging.getLogger("talentlens.llm")
T = TypeVar("T", bound=BaseModel)

# USD per million tokens (input, output). Unknown models are tracked at zero cost and logged.
PRICING: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


class BudgetExceeded(LLMError):
    def __init__(self) -> None:
        super().__init__("LLM budget exhausted for this organisation", transient=False)


class CircuitOpen(LLMError):
    def __init__(self, model: str) -> None:
        super().__init__(f"circuit open for {model}", transient=True)


@dataclass
class CircuitBreaker:
    """Opens after `threshold` consecutive failures; after `cooldown_s` one trial call is let
    through (half-open)."""

    threshold: int = 5
    cooldown_s: float = 30.0
    failures: int = 0
    opened_at: float | None = None

    def allow(self) -> bool:
        if self.opened_at is None:
            return True
        return time.monotonic() - self.opened_at >= self.cooldown_s  # half-open trial

    def record(self, ok: bool) -> None:
        if ok:
            self.failures, self.opened_at = 0, None
        else:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = time.monotonic()


@dataclass
class GatewayStats:
    calls: int = 0
    cache_hits: int = 0
    failures: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


@dataclass
class LLMGateway:
    provider: Provider
    model: str
    fallback_model: str | None = None
    budget_usd: float = 25.0
    max_concurrency: int = 8
    stats: GatewayStats = field(default_factory=GatewayStats)
    _cache: dict[str, BaseModel] = field(default_factory=dict)
    _breakers: dict[str, CircuitBreaker] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _sem: threading.BoundedSemaphore | None = None

    def __post_init__(self) -> None:
        self._sem = threading.BoundedSemaphore(self.max_concurrency)

    def generate(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        prompt_version: str,
        max_tokens: int = 4000,
    ) -> tuple[T, str]:
        """Return (validated output, model that produced it). Raises LLMError when all fail."""
        key = hashlib.sha256(
            "\x1f".join([prompt_version, schema.__name__, system, user]).encode()
        ).hexdigest()
        with self._lock:
            if key in self._cache:
                self.stats.cache_hits += 1
                metrics.LLM_CALLS.labels(self.model, "cache").inc()
                cached = self._cache[key]
                return schema.model_validate(cached.model_dump()), "cache"

        last_error: LLMError | None = None
        for model in [m for m in (self.model, self.fallback_model) if m]:
            breaker = self._breakers.setdefault(model, CircuitBreaker())
            if not breaker.allow():
                metrics.LLM_CALLS.labels(model, "circuit_open").inc()
                last_error = CircuitOpen(model)
                continue
            if self.stats.cost_usd >= self.budget_usd:
                metrics.LLM_CALLS.labels(model, "budget").inc()
                raise BudgetExceeded()
            started = time.perf_counter()
            assert self._sem is not None
            with (
                self._sem,
                span("llm.generate", **{"llm.model": model, "llm.prompt": prompt_version}),
            ):
                try:
                    out, usage = self.provider.complete(
                        model=model,
                        system=system,
                        user=user,
                        schema=schema,
                        max_tokens=max_tokens,
                    )
                except LLMError as exc:
                    breaker.record(ok=False)
                    metrics.LLM_CALLS.labels(model, "error").inc()
                    with self._lock:
                        self.stats.failures += 1
                    log.warning(
                        "llm_call_failed",
                        extra={"model": model, "error": str(exc), "transient": exc.transient},
                    )
                    last_error = exc
                    if not exc.transient:
                        break
                    continue
            breaker.record(ok=True)
            cost = self._account(model, usage)
            metrics.LLM_CALLS.labels(model, "ok").inc()
            metrics.LLM_LATENCY.labels(model).observe(time.perf_counter() - started)
            metrics.LLM_TOKENS.labels(model, "input").inc(usage.input_tokens)
            metrics.LLM_TOKENS.labels(model, "output").inc(usage.output_tokens)
            metrics.LLM_COST.labels(model).inc(cost)
            log.info(
                "llm_call",
                extra={
                    "model": model,
                    "prompt_version": prompt_version,
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                    "input_tokens": usage.input_tokens,
                    "output_tokens": usage.output_tokens,
                    "cost_usd": round(cost, 5),
                },
            )
            with self._lock:
                self._cache[key] = out
            return out, model
        raise last_error or LLMError("no model available")

    def _account(self, model: str, usage: Usage) -> float:
        price_in, price_out = PRICING.get(model, (0.0, 0.0))
        if model not in PRICING:
            log.warning("llm_unknown_pricing", extra={"model": model})
        cost = (usage.input_tokens * price_in + usage.output_tokens * price_out) / 1_000_000
        with self._lock:
            self.stats.calls += 1
            self.stats.input_tokens += usage.input_tokens
            self.stats.output_tokens += usage.output_tokens
            self.stats.cost_usd += cost
        return cost


def build_gateway(settings: Settings | None = None) -> LLMGateway | None:
    """Create the configured gateway, or None when the LLM judge is disabled."""
    s = settings or get_settings()
    if s.llm_provider == "none":
        return None
    if s.llm_provider == "anthropic":
        from talentlens.llm.providers import AnthropicProvider

        key = s.anthropic_api_key.get_secret_value() if s.anthropic_api_key else None
        provider: Provider = AnthropicProvider(key, s.llm_timeout_s, s.llm_max_retries)
    elif s.llm_provider == "openai":
        from talentlens.llm.openai_provider import OpenAIProvider

        key = s.openai_api_key.get_secret_value() if s.openai_api_key else None
        provider = OpenAIProvider(key, s.llm_timeout_s, s.llm_max_retries)
    else:
        raise ValueError("The fake provider is for tests; construct LLMGateway directly")
    return LLMGateway(
        provider=provider,
        model=s.llm_model,
        fallback_model=s.llm_fallback_model,
        budget_usd=s.llm_budget_usd,
        max_concurrency=s.llm_max_concurrency,
    )
