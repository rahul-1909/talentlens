from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status

from talentlens.api.deps import Ctx, SettingsDep, not_found, require
from talentlens.api.routers.jobs import get_job
from talentlens.api.schemas import BatchOut
from talentlens.db.models import Batch
from talentlens.observability.logging import request_id_var
from talentlens.security.rbac import Perm
from talentlens.services import audit
from talentlens.storage import get_store, new_key

router = APIRouter(tags=["batches"])
Uploader = Annotated[Ctx, Depends(require(Perm.UPLOAD))]
Reader = Annotated[Ctx, Depends(require(Perm.READ))]
MAX_FILES_PER_REQUEST = 200
CHUNK = 1024 * 1024


async def _read_capped(f: UploadFile, cap: int) -> bytes:
    """Read in chunks and stop at the cap, so a huge file never sits whole in memory."""
    buf = bytearray()
    while chunk := await f.read(CHUNK):
        buf += chunk
        if len(buf) > cap:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")
    return bytes(buf)


@router.post(
    "/jobs/{job_id}/batches", response_model=BatchOut, status_code=status.HTTP_202_ACCEPTED
)
async def upload(
    job_id: uuid.UUID,
    files: list[UploadFile],
    request: Request,
    ctx: Uploader,
    settings: SettingsDep,
) -> Batch:
    """Accept resumes (PDF, DOCX, TXT or ZIP) and queue them for scoring. Returns at once;
    poll the batch for progress. Files are validated in the worker, by content not name."""
    job = get_job(ctx, job_id)
    if not job.spec_confirmed:
        raise HTTPException(status.HTTP_409_CONFLICT, "Confirm the job's requirements first")
    if not job.is_open:
        raise HTTPException(status.HTTP_409_CONFLICT, "This job is closed")
    if not files or len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(
            422,
            f"Send 1 to {MAX_FILES_PER_REQUEST} files (use a ZIP for more)",
        )
    if not request.app.state.upload_limiter.hit(f"upload:{ctx.scope.org_id}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Upload limit reached, try later")

    batch = ctx.scope.add(Batch(job_id=job.id, created_by=ctx.user.id, files=[]))
    ctx.session.flush()
    store = get_store()
    stored: list[dict] = []
    cap = max(settings.max_file_bytes, settings.max_zip_uncompressed_bytes // 4)
    try:
        for f in files:
            data = await _read_capped(f, cap)
            key = new_key(ctx.scope.org_id, batch.id)
            store.put(key, data)
            stored.append({"key": key, "name": (f.filename or "upload")[:200]})
    except Exception:
        for s in stored:
            store.delete(s["key"])
        raise
    batch.files = stored
    audit.record(
        ctx.session,
        org_id=ctx.scope.org_id,
        actor_id=ctx.user.id,
        action="batch.uploaded",
        target_type="batch",
        target_id=batch.id,
        job_id=str(job.id),
        files=len(stored),
    )
    ctx.session.commit()  # the worker must see the batch before it starts

    from talentlens.workers.tasks import score_batch

    # The request ID travels with the task, so worker logs and the batch.scored audit
    # entry link back to the upload that caused them.
    score_batch.delay(str(ctx.scope.org_id), str(batch.id), request_id=request_id_var.get())
    ctx.session.refresh(batch)
    return batch


@router.get("/jobs/{job_id}/batches", response_model=list[BatchOut])
def list_batches(job_id: uuid.UUID, ctx: Reader) -> list[Batch]:
    get_job(ctx, job_id)
    q = ctx.scope.select(Batch).where(Batch.job_id == job_id).order_by(Batch.created_at.desc())
    return list(ctx.session.scalars(q.limit(20)))


@router.get("/batches/{batch_id}", response_model=BatchOut)
def read_batch(batch_id: uuid.UUID, ctx: Reader) -> Batch:
    batch = ctx.scope.get(Batch, batch_id)
    if batch is None:
        raise not_found("Batch")
    return batch
