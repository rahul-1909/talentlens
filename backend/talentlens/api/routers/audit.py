from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from talentlens.api.deps import Ctx, require
from talentlens.api.schemas import AuditOut, Page
from talentlens.db.models import AuditLog
from talentlens.security.rbac import Perm

router = APIRouter(prefix="/audit", tags=["audit"])
Auditor = Annotated[Ctx, Depends(require(Perm.AUDIT_READ))]


@router.get("", response_model=Page[AuditOut])
def list_audit(
    ctx: Auditor,
    action: str | None = Query(default=None, max_length=60),
    target_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> Page[AuditOut]:
    q = ctx.scope.select(AuditLog)
    if action:
        q = q.where(AuditLog.action == action)
    if target_id:
        q = q.where(AuditLog.target_id == target_id)
    total = ctx.session.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = ctx.session.scalars(q.order_by(AuditLog.at.desc()).limit(limit).offset(offset))
    return Page(
        items=[AuditOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset
    )
