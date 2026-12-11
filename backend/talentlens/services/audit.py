"""Audit trail: who did what to which candidate, and when. Written in the same transaction
as the action itself, so an action can never succeed without its audit record."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from talentlens.db.models import AuditLog
from talentlens.observability.logging import request_id_var


def record(
    session: Session,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    action: str,
    target_type: str | None = None,
    target_id: uuid.UUID | str | None = None,
    **detail: Any,
) -> None:
    session.add(
        AuditLog(
            org_id=org_id,
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id else None,
            detail=detail,
            request_id=request_id_var.get(),
        )
    )
