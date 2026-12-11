"""Batch scoring and data lifecycle (erasure, retention). Called by Celery workers.

`process_batch` is idempotent: a finished batch is never re-scored, and all candidates of
a batch are committed in one transaction, so a crash mid-batch leaves nothing half-written
and the retry starts clean. A resume already scored for the same job (same bytes) is not
scored or charged again.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from talentlens.config import Settings
from talentlens.core.models import JobSpec
from talentlens.core.parsing import Document, expand_upload
from talentlens.core.pipeline import Screener
from talentlens.db.models import (
    Batch,
    BatchStatus,
    Candidate,
    Job,
    Organization,
    utcnow,
)
from talentlens.db.session import TenantScope
from talentlens.llm.gateway import build_gateway
from talentlens.observability import metrics
from talentlens.observability.tracing import span
from talentlens.services import audit
from talentlens.storage import ObjectStore, new_key

log = logging.getLogger("talentlens.screening")


def process_batch(
    session: Session,
    org_id: uuid.UUID,
    batch_id: uuid.UUID,
    store: ObjectStore,
    settings: Settings,
    screener: Screener | None = None,
) -> Batch:
    scope = TenantScope(session, org_id)
    batch = scope.get(Batch, batch_id)
    if batch is None:
        raise LookupError(f"batch {batch_id} not found")
    if batch.status == BatchStatus.DONE:
        return batch  # idempotent re-delivery
    batch.status = BatchStatus.PROCESSING
    session.commit()
    started = time.perf_counter()

    job = scope.get(Job, batch.job_id)
    assert job is not None
    spec = JobSpec.model_validate(job.spec)
    org = session.get(Organization, org_id)
    retention = org.retention_days if org else settings.default_retention_days

    docs: list[Document] = []
    errors: list[str] = []
    for f in batch.files:
        d, e = expand_upload(f["name"], store.get(f["key"]), settings)
        docs += d
        errors += e

    known = set(
        session.scalars(
            select(Candidate.content_hash).where(
                Candidate.org_id == org_id, Candidate.job_id == job.id
            )
        ).all()
    )
    fresh: dict[str, Document] = {}
    for d in docs:
        if d.content_hash not in known and d.content_hash not in fresh:
            fresh[d.content_hash] = d
    duplicates = len(docs) - len(fresh)

    if screener is None:
        screener = Screener(settings=settings, gateway=build_gateway(settings))
    llm_skipped = None
    if screener.gateway is not None:
        budget = org.llm_monthly_budget_usd if org else settings.llm_budget_usd
        remaining = budget - month_to_date_spend(session, org_id)
        if remaining <= 0:
            screener.gateway = None  # score without the judge rather than overspend
            llm_skipped = "monthly_budget"
            metrics.BUDGET_SKIPS.inc()
        else:
            screener.gateway.budget_usd = min(screener.gateway.budget_usd, remaining)
    with span("batch.score", **{"batch.id": str(batch.id), "batch.resumes": len(fresh)}):
        results = screener.screen(spec, list(fresh.values()))

    written: list[str] = []
    try:
        for r in results:
            doc = fresh[r.content_hash]
            key = new_key(org_id, batch.id)
            store.put(key, doc.raw or doc.text.encode())
            written.append(key)
            scope.add(
                Candidate(
                    job_id=job.id,
                    batch_id=batch.id,
                    source_name=doc.name[:300],
                    content_hash=doc.content_hash,
                    storage_key=key,
                    redacted_text=screener.prepare(doc).text,
                    score_total=r.total,
                    confidence=r.confidence,
                    recommendation=r.recommendation,
                    flags=[f.value for f in r.flags],
                    result=r.model_dump(mode="json"),
                    model_version=r.model_version,
                    prompt_version=r.prompt_version,
                    delete_after=utcnow() + timedelta(days=retention),
                )
            )
        batch.total = len(docs)
        batch.scored = len(results)
        batch.duplicates = duplicates
        batch.errors = errors
        batch.llm_cost_usd = screener.gateway.stats.cost_usd if screener.gateway else 0.0
        batch.status = BatchStatus.DONE
        batch.finished_at = utcnow()
        audit.record(
            session,
            org_id=org_id,
            actor_id=batch.created_by,
            action="batch.scored",
            target_type="batch",
            target_id=batch.id,
            scored=len(results),
            duplicates=duplicates,
            rejected_files=len(errors),
            llm_cost_usd=round(batch.llm_cost_usd, 4),
            llm_skipped=llm_skipped,
        )
        session.commit()
    except Exception:
        session.rollback()
        for key in written:  # best effort: don't leave orphaned resume files behind
            store.delete(key)
        raise

    # Uploaded archives are split into one object per candidate; the originals go.
    for f in batch.files:
        store.delete(f["key"])
    metrics.BATCH_SECONDS.observe(time.perf_counter() - started)
    metrics.RESUMES.labels("scored").inc(len(results))
    metrics.RESUMES.labels("duplicate").inc(duplicates)
    metrics.RESUMES.labels("rejected").inc(len(errors))
    for r in results:
        metrics.RECOMMENDATIONS.labels(r.recommendation).inc()
        for flag in r.flags:
            metrics.FLAGS.labels(flag.value).inc()
    log.info("batch_done", extra={"batch": str(batch.id), "scored": len(results)})
    return batch


def month_to_date_spend(session: Session, org_id: uuid.UUID) -> float:
    now = utcnow()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = session.scalar(
        select(func.coalesce(func.sum(Batch.llm_cost_usd), 0.0)).where(
            Batch.org_id == org_id, Batch.created_at >= start
        )
    )
    return float(total or 0.0)


def mark_failed(session: Session, org_id: uuid.UUID, batch_id: uuid.UUID) -> None:
    batch = TenantScope(session, org_id).get(Batch, batch_id)
    if batch and batch.status != BatchStatus.DONE:
        metrics.BATCH_FAILURES.inc()
        batch.status = BatchStatus.FAILED
        batch.errors = [*batch.errors, "processing failed; the team has been alerted"]
        session.commit()


def erase_candidate(
    session: Session,
    scope: TenantScope,
    candidate: Candidate,
    store: ObjectStore,
    actor_id: uuid.UUID | None,
    reason: str,
) -> None:
    """Right to erasure: file, text, score and stage history go; a tombstone stays."""
    store.delete(candidate.storage_key)
    cid = candidate.id
    session.delete(candidate)  # stage_events cascade
    audit.record(
        session,
        org_id=scope.org_id,
        actor_id=actor_id,
        action="candidate.erased",
        target_type="candidate",
        target_id=cid,
        reason=reason,
    )


def purge_expired(session: Session, store: ObjectStore) -> int:
    """Retention policy: erase every candidate past its delete-after date, org by org."""
    purged = 0
    for org_id in session.scalars(select(Organization.id)).all():
        scope = TenantScope(session, org_id)
        expired = session.scalars(
            scope.select(Candidate).where(Candidate.delete_after < utcnow())
        ).all()
        for c in expired:
            erase_candidate(session, scope, c, store, None, reason="retention_policy")
            purged += 1
        session.commit()
    return purged
