from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from talentlens.api.deps import Ctx, not_found, require
from talentlens.api.schemas import UserCreate, UserOut
from talentlens.db.models import User
from talentlens.security import auth
from talentlens.security.rbac import Perm
from talentlens.services import audit

router = APIRouter(prefix="/users", tags=["users"])
Admin = Annotated[Ctx, Depends(require(Perm.USERS_ADMIN))]


@router.get("", response_model=list[UserOut])
def list_users(ctx: Admin) -> list[User]:
    q = select(User).where(User.org_id == ctx.scope.org_id).order_by(User.created_at)
    return list(ctx.session.scalars(q))


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, ctx: Admin) -> User:
    email = body.email.strip().lower()
    if ctx.session.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with this e-mail already exists")
    try:
        pw = auth.hash_password(body.password)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    user = User(org_id=ctx.scope.org_id, email=email, password_hash=pw, role=body.role)
    ctx.session.add(user)
    ctx.session.flush()
    audit.record(
        ctx.session,
        org_id=ctx.scope.org_id,
        actor_id=ctx.user.id,
        action="user.created",
        target_type="user",
        target_id=user.id,
        role=str(body.role),
    )
    ctx.session.commit()
    return user


@router.post("/{user_id}/deactivate", response_model=UserOut)
def deactivate(user_id: uuid.UUID, ctx: Admin) -> User:
    user = ctx.session.get(User, user_id)
    if user is None or user.org_id != ctx.scope.org_id:
        raise not_found("User")
    if user.id == ctx.user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate yourself")
    user.is_active = False
    auth.revoke_all(ctx.session, user.id)  # access tokens die too: deps re-check is_active
    audit.record(
        ctx.session,
        org_id=ctx.scope.org_id,
        actor_id=ctx.user.id,
        action="user.deactivated",
        target_type="user",
        target_id=user.id,
    )
    ctx.session.commit()
    return user
