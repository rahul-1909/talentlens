"""Celery app and tasks.

Reliability settings:
- acks_late + reject_on_worker_lost: a task is only acknowledged after it finishes, so a
  worker crash re-delivers it instead of losing it (tasks are idempotent, see screening).
- prefetch 1: long scoring jobs are spread across workers instead of piling on one.
- transient DB errors retry with exponential backoff and jitter; after the last retry the
  batch is marked failed so the UI never shows "processing" forever.

Scale workers horizontally on queue depth (KEDA / HPA on Redis list length).
"""

from __future__ import annotations

import os
import uuid

from celery import Celery, signals
from sqlalchemy.exc import OperationalError

from talentlens.config import get_settings
from talentlens.db.session import get_engine, get_sessionmaker
from talentlens.observability.logging import configure_logging, request_id_var
from talentlens.observability.tracing import setup_tracing
from talentlens.services import screening
from talentlens.storage import get_store

settings = get_settings()
app = Celery("talentlens", broker=settings.broker_url)
app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=60 * 30,
    task_soft_time_limit=60 * 25,
    task_always_eager=settings.tasks_eager,
    task_eager_propagates=True,
    beat_schedule={
        "retention-purge": {"task": "talentlens.purge_expired", "schedule": 60 * 60 * 24},
    },
)


@signals.worker_init.connect
def _worker_metrics(**_):
    """Serve merged /metrics for all worker processes from the parent process."""
    configure_logging(settings.log_level)
    if settings.worker_metrics_port:
        from prometheus_client import CollectorRegistry, multiprocess, start_http_server

        registry = CollectorRegistry()
        if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
            multiprocess.MultiProcessCollector(registry)
        start_http_server(settings.worker_metrics_port, registry=registry)


@signals.worker_process_init.connect
def _worker_tracing(**_):
    # After fork: each child process gets its own exporter and DB connections.
    setup_tracing("talentlens-worker", settings.otel_endpoint, engine=get_engine(), celery=True)


@signals.worker_process_shutdown.connect
def _worker_metrics_cleanup(pid=None, **_):
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        multiprocess.mark_process_dead(pid or os.getpid())


@app.task(
    name="talentlens.score_batch",
    bind=True,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def score_batch(self, org_id: str, batch_id: str, request_id: str | None = None) -> dict:
    token = request_id_var.set(request_id or f"task-{self.request.id}")
    session = get_sessionmaker()()
    try:
        batch = screening.process_batch(
            session, uuid.UUID(org_id), uuid.UUID(batch_id), get_store(), get_settings()
        )
        return {"batch_id": batch_id, "status": str(batch.status), "scored": batch.scored}
    except Exception as exc:
        session.rollback()
        will_retry = isinstance(exc, OperationalError) and self.request.retries < self.max_retries
        if not will_retry:
            screening.mark_failed(session, uuid.UUID(org_id), uuid.UUID(batch_id))
        raise
    finally:
        session.close()
        request_id_var.reset(token)


@app.task(name="talentlens.purge_expired")
def purge_expired() -> int:
    session = get_sessionmaker()()
    try:
        return screening.purge_expired(session, get_store())
    finally:
        session.close()
