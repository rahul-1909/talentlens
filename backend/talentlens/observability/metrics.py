"""Prometheus metrics.

Rules that keep metrics safe and cheap:
- Labels are small fixed sets (route templates, model names, outcomes). Never an org ID,
  candidate ID, e-mail or file name: metrics are visible to whoever runs Prometheus, and
  unbounded labels would blow up its memory.
- Works with several processes (uvicorn workers, Celery prefork children): when
  PROMETHEUS_MULTIPROC_DIR is set, each process writes its samples there and the scrape
  endpoint merges them.
"""

from __future__ import annotations

import os

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
    multiprocess,
)

LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)

HTTP_REQUESTS = Counter("tl_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "tl_http_request_seconds", "HTTP request latency", ["method", "route"], buckets=LATENCY_BUCKETS
)
LOGIN_FAILURES = Counter("tl_login_failures_total", "Failed sign-ins", ["reason"])

BATCH_SECONDS = Histogram(
    "tl_batch_seconds",
    "Time to score one upload batch",
    buckets=(1, 5, 15, 30, 60, 120, 300, 600, 1200),
)
BATCH_FAILURES = Counter("tl_batch_failures_total", "Batches that failed")
RESUMES = Counter(
    "tl_resumes_total", "Resumes by outcome", ["outcome"]
)  # scored|duplicate|rejected
RECOMMENDATIONS = Counter("tl_recommendations_total", "System recommendations", ["recommendation"])
FLAGS = Counter("tl_flags_total", "Flags raised on scored resumes", ["flag"])
DECISIONS = Counter(
    "tl_human_decisions_total",
    "Stage changes made by people, against what the system recommended",
    ["system_recommendation", "to_stage"],
)
BUDGET_SKIPS = Counter(
    "tl_llm_budget_skips_total", "Batches scored without the AI judge because a budget ran out"
)

LLM_CALLS = Counter(
    "tl_llm_calls_total", "AI judge calls", ["model", "outcome"]
)  # ok|error|cache|circuit_open|budget
LLM_TOKENS = Counter("tl_llm_tokens_total", "AI judge tokens", ["model", "direction"])
LLM_COST = Counter("tl_llm_cost_usd_total", "AI judge spend in USD", ["model"])
LLM_LATENCY = Histogram(
    "tl_llm_call_seconds",
    "AI judge call latency",
    ["model"],
    buckets=(0.5, 1, 2, 5, 10, 20, 40, 60),
)


def render() -> tuple[bytes, str]:
    """Current metrics in Prometheus text format, merged across processes if needed."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(), CONTENT_TYPE_LATEST
