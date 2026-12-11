from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from talentlens.api.deps import Ctx, not_found, require
from talentlens.api.schemas import JobCreate, JobOut, JobSpecIn
from talentlens.core.jd import parse_job_description
from talentlens.core.taxonomy import default_taxonomy
from talentlens.db.models import Job
from talentlens.security.rbac import Perm
from talentlens.services import audit

router = APIRouter(prefix="/jobs", tags=["jobs"])
Reader = Annotated[Ctx, Depends(require(Perm.READ))]
Writer = Annotated[Ctx, Depends(require(Perm.JOBS_WRITE))]


def get_job(ctx: Ctx, job_id: uuid.UUID) -> Job:
    job = ctx.scope.get(Job, job_id)
    if job is None:
        raise not_found("Job")
    return job


@router.post("", response_model=JobOut, status_code=status.HTTP_201_CREATED)
def create_job(body: JobCreate, ctx: Writer) -> Job:
    """Parse the JD into a draft requirement list. A recruiter must confirm (and can edit) it
    before any resume is scored: the machine's reading of the JD is never used unchecked."""
    spec = parse_job_description(body.title, body.description)
    job = ctx.scope.add(
        Job(
            title=body.title,
            description=body.description,
            spec=spec.model_dump(),
            created_by=ctx.user.id,
        )
    )
    ctx.session.flush()
    audit.record(
        ctx.session,
        org_id=ctx.scope.org_id,
        actor_id=ctx.user.id,
        action="job.created",
        target_type="job",
        target_id=job.id,
    )
    ctx.session.commit()
    return job


@router.get("", response_model=list[JobOut])
def list_jobs(ctx: Reader) -> list[Job]:
    return list(ctx.session.scalars(ctx.scope.select(Job).order_by(Job.created_at.desc())))


@router.get("/{job_id}", response_model=JobOut)
def read_job(job_id: uuid.UUID, ctx: Reader) -> Job:
    return get_job(ctx, job_id)


@router.put("/{job_id}/spec", response_model=JobOut)
def confirm_spec(job_id: uuid.UUID, body: JobSpecIn, ctx: Writer) -> Job:
    job = get_job(ctx, job_id)
    tax = default_taxonomy()

    def canon(names: list[str]) -> list[str]:
        out: list[str] = []
        for n in names:
            c = tax.resolve(n)
            if c is None:
                raise HTTPException(422, f"Unknown skill: {n[:60]!r}")
            if c not in out:
                out.append(c)
        return out

    must = canon(body.must_have)
    if not must:
        raise HTTPException(422, "Add at least one must-have")
    nice = [s for s in canon(body.nice_to_have) if s not in must]
    job.spec = {**job.spec, "must_have": must, "nice_to_have": nice, "min_years": body.min_years}
    job.spec_confirmed = True
    audit.record(
        ctx.session,
        org_id=ctx.scope.org_id,
        actor_id=ctx.user.id,
        action="job.spec_confirmed",
        target_type="job",
        target_id=job.id,
        must_have=must,
        nice_to_have=nice,
        min_years=body.min_years,
    )
    ctx.session.commit()
    return job
