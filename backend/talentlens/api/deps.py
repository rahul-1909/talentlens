"""Request dependencies: DB session, authenticated principal, permission checks."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from talentlens.config import Settings
from talentlens.db.models import User
from talentlens.db.session import TenantScope, session_scope
from talentlens.security.auth import AuthError, decode_access_token
from talentlens.security.rbac import Perm, allowed

oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_db() -> Iterator[Session]:
    yield from session_scope()


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
DB = Annotated[Session, Depends(get_db)]

_UNAUTHORIZED = HTTPException(
    status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"}
)


@dataclass
class Ctx:
    user: User
    scope: TenantScope

    @property
    def session(self) -> Session:
        return self.scope.session


def current_ctx(token: Annotated[str, Depends(oauth2)], db: DB, settings: SettingsDep) -> Ctx:
    try:
        principal = decode_access_token(token, settings)
    except AuthError:
        raise _UNAUTHORIZED from None
    # The DB, not the token, is authoritative: deactivation or a role change applies at once.
    user = db.get(User, principal.user_id)
    if user is None or not user.is_active or user.org_id != principal.org_id:
        raise _UNAUTHORIZED
    return Ctx(user=user, scope=TenantScope(db, user.org_id))


def require(perm: Perm):
    def check(ctx: Annotated[Ctx, Depends(current_ctx)]) -> Ctx:
        if not allowed(ctx.user.role, perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed for your role")
        return ctx

    return check


def not_found(what: str = "Resource") -> HTTPException:
    # Same answer for "doesn't exist" and "belongs to another organisation".
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")
