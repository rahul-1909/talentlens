from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select

from talentlens.api.deps import Ctx, not_found, require
from talentlens.api.schemas import (
    CandidateDetail,
    CandidateSummary,
    Page,
    StageChange,
    StageEventOut,
)
from talentlens.db.models import Candidate, Stage, StageEvent
from talentlens.observability import metrics
from talentlens.security.rbac import Perm
from talentlens.services import audit
from talentlens.services.screening import erase_candidate
from talentlens.storage import get_store

router = APIRouter(tags=["candidates"])
Reader = Annotated[Ctx, Depends(require(Perm.READ))]
Stager = Annotated[Ctx, Depends(require(Perm.STAGE))]
Eraser = Annotated[Ctx, Depends(require(Perm.ERASE))]

# Every move is a human decision. "declined" can be undone (back to new) but nothing
# moves a candidate without a person choosing to.
TRANSITIONS: dict[Stage, set[Stage]] = {
    Stage.NEW: {Stage.SHORTLISTED, Stage.DECLINED},
    Stage.SHORTLISTED: {Stage.INTERVIEW, Stage.DECLINED, Stage.NEW},
    Stage.INTERVIEW: {Stage.OFFER, Stage.DECLINED},
    Stage.OFFER: {Stage.HIRED, Stage.DECLINED},
    Stage.HIRED: set(),
    Stage.DECLINED: {Stage.NEW},
}
REVEALED = {Stage.SHORTLISTED, Stage.INTERVIEW, Stage.OFFER, Stage.HIRED}


def display_name(c: Candidate) -> str:
    """Blind review: the file name (often the person's name) stays hidden until a human has
    shortlisted the candidate on the merits."""
    return c.source_name if Stage(c.stage) in REVEALED else f"Candidate {str(c.id)[:8]}"


def _summary(c: Candidate) -> CandidateSummary:
    return CandidateSummary(
        id=c.id,
        job_id=c.job_id,
        display_name=display_name(c),
        stage=c.stage,
        score_total=c.score_total,
        confidence=c.confidence,
        recommendation=c.recommendation,
        flags=c.flags,
        explanation=c.result.get("explanation", ""),
    )


def _get(ctx: Ctx, candidate_id: uuid.UUID) -> Candidate:
    c = ctx.scope.get(Candidate, candidate_id)
    if c is None:
        raise not_found("Candidate")
    return c


@router.get("/jobs/{job_id}/candidates", response_model=Page[CandidateSummary])
def ranking(
    job_id: uuid.UUID,
    ctx: Reader,
    stage: Stage | None = None,
    recommendation: str | None = Query(default=None, pattern="^(shortlist|review|not_a_match)$"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> Page[CandidateSummary]:
    q = ctx.scope.select(Candidate).where(Candidate.job_id == job_id)
    if stage:
        q = q.where(Candidate.stage == stage)
    if recommendation:
        q = q.where(Candidate.recommendation == recommendation)
    total = ctx.session.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = ctx.session.scalars(
        q.order_by(Candidate.score_total.desc(), Candidate.confidence.desc(), Candidate.id)
        .limit(limit)
        .offset(offset)
    )
    return Page(items=[_summary(c) for c in rows], total=total, limit=limit, offset=offset)


@router.get("/candidates/{candidate_id}", response_model=CandidateDetail)
def detail(candidate_id: uuid.UUID, ctx: Reader) -> CandidateDetail:
    c = _get(ctx, candidate_id)
    history = ctx.session.scalars(
        ctx.scope.select(StageEvent).where(StageEvent.candidate_id == c.id).order_by(StageEvent.at)
    ).all()  # load now: the commit below hands the connection back (found by the load test)
    audit.record(
        ctx.session,
        org_id=ctx.scope.org_id,
        actor_id=ctx.user.id,
        action="candidate.viewed",
        target_type="candidate",
        target_id=c.id,
    )
    ctx.session.commit()
    r = c.result
    return CandidateDetail(
        **_summary(c).model_dump(),
        breakdown=r["breakdown"],
        skill_matches=r["skill_matches"],
        evidence=r.get("evidence", []),
        years_experience=r["years_experience"],
        injection_findings=r.get("injection_findings", []),
        hidden_while_scoring=r.get("redaction", {}).get("counts", {}),
        redacted_text=c.redacted_text,
        model_version=c.model_version,
        prompt_version=c.prompt_version,
        history=[StageEventOut.model_validate(h) for h in history],
    )


@router.post("/candidates/{candidate_id}/stage", response_model=CandidateSummary)
def change_stage(candidate_id: uuid.UUID, body: StageChange, ctx: Stager) -> CandidateSummary:
    c = _get(ctx, candidate_id)
    current = Stage(c.stage)
    if body.to not in TRANSITIONS[current]:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot move a candidate from {current} to {body.to}"
        )
    ctx.scope.add(
        StageEvent(
            candidate_id=c.id,
            from_stage=current,
            to_stage=body.to,
            note=body.note,
            actor_id=ctx.user.id,
        )
    )
    c.stage = body.to
    metrics.DECISIONS.labels(c.recommendation, str(body.to)).inc()
    audit.record(
        ctx.session,
        org_id=ctx.scope.org_id,
        actor_id=ctx.user.id,
        action="candidate.stage_changed",
        target_type="candidate",
        target_id=c.id,
        from_stage=str(current),
        to_stage=str(body.to),
        system_recommendation=c.recommendation,  # lets audits measure human override rates
    )
    ctx.session.commit()
    return _summary(c)


@router.get("/candidates/{candidate_id}/file")
def download(candidate_id: uuid.UUID, ctx: Stager) -> Response:
    """The original file shows identity, so it unlocks only after shortlisting."""
    c = _get(ctx, candidate_id)
    if Stage(c.stage) not in REVEALED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Shortlist the candidate to see the file")
    data = get_store().get(c.storage_key)
    audit.record(
        ctx.session,
        org_id=ctx.scope.org_id,
        actor_id=ctx.user.id,
        action="candidate.file_downloaded",
        target_type="candidate",
        target_id=c.id,
    )
    ctx.session.commit()
    return Response(
        data,
        media_type="application/octet-stream",  # never rendered inline by the browser
        headers={"Content-Disposition": f'attachment; filename="candidate-{c.id}"'},
    )


@router.delete("/candidates/{candidate_id}", status_code=status.HTTP_204_NO_CONTENT)
def erase(
    candidate_id: uuid.UUID,
    ctx: Eraser,
    reason: str = Query(default="candidate_request", max_length=200),
) -> None:
    c = _get(ctx, candidate_id)
    erase_candidate(ctx.session, ctx.scope, c, get_store(), ctx.user.id, reason)
    ctx.session.commit()
