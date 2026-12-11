"""OpenTelemetry tracing: off unless TL_OTEL_ENDPOINT is set.

One trace follows a request through the API, the database, the queue, the worker and the
AI judge. Spans carry counts, model names and IDs of our own records; never resume text,
names or e-mails. SQL spans record statements with placeholders, not the bound values.

The core engine depends only on `span()`, which is a no-op when OpenTelemetry isn't
installed, so the CLI and eval run without it.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

log = logging.getLogger("talentlens.tracing")

try:
    from opentelemetry import trace as _trace

    _tracer = _trace.get_tracer("talentlens")
except ImportError:  # pragma: no cover - tracing extras not installed
    _trace = None
    _tracer = None


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    if _tracer is None:
        yield None
        return
    with _tracer.start_as_current_span(name) as s:
        for k, v in attributes.items():
            if v is not None:
                s.set_attribute(k, v)
        yield s


def setup_tracing(
    service_name: str, endpoint: str | None, *, app=None, engine=None, celery: bool = False
) -> bool:
    """Install the exporter and auto-instrumentation. Returns False when disabled."""
    if not endpoint or _trace is None:
        return False
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
    )
    _trace.set_tracer_provider(provider)
    instrument(app=app, engine=engine, celery=celery)
    log.info("tracing_enabled", extra={"service": service_name})
    return True


def instrument(*, app=None, engine=None, celery: bool = False) -> None:
    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics")
    if engine is not None:
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        SQLAlchemyInstrumentor().instrument(engine=engine)
    if celery:
        from opentelemetry.instrumentation.celery import CeleryInstrumentor

        CeleryInstrumentor().instrument()
