from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm

from talentlens.api.deps import DB, Ctx, SettingsDep, current_ctx
from talentlens.api.schemas import RefreshIn, TokenOut, UserOut
from talentlens.config import Settings
from talentlens.db.session import bind_tenant
from talentlens.observability import metrics
from talentlens.security import auth
from talentlens.services import audit

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request, settings: Settings) -> str:
    """The address per-IP limits count. Never a value the client fully controls."""
    secret = settings.proxy_secret.get_secret_value() if settings.proxy_secret else ""
    forwarded_by_web = request.headers.get("x-tl-client-ip", "")
    if (
        secret
        and forwarded_by_web
        and hmac.compare_digest(request.headers.get("x-tl-proxy-key", ""), secret)
    ):
        return forwarded_by_web[:64]
    hops = settings.trusted_proxy_hops
    if hops > 0:
        parts = [
            p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()
        ]
        if len(parts) >= hops:
            return parts[-hops][:64]
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=TokenOut)
def login(
    request: Request,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DB,
    settings: SettingsDep,
) -> TokenOut:
    limiter = request.app.state.login_limiter
    email = form.username.strip().lower()
    # Two keys: one stops guessing many passwords for one account, one stops one
    # address spraying many accounts.
    if not (
        limiter.hit(f"login:acct:{email}")
        and limiter.hit(f"login:ip:{_client_ip(request, settings)}")
    ):
        metrics.LOGIN_FAILURES.labels("rate_limited").inc()
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts, try later")
    try:
        user = auth.authenticate(db, email, form.password)
    except auth.AuthError:
        metrics.LOGIN_FAILURES.labels("bad_credentials").inc()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid e-mail or password") from None
    tokens = auth.issue_tokens(db, user, settings)
    bind_tenant(db, user.org_id)  # the audit row is tenant data: RLS checks it
    audit.record(db, org_id=user.org_id, actor_id=user.id, action="auth.login")
    db.commit()
    return TokenOut(**tokens.__dict__)


@router.post("/refresh", response_model=TokenOut)
def refresh(body: RefreshIn, db: DB, settings: SettingsDep) -> TokenOut:
    try:
        tokens = auth.rotate_refresh_token(db, body.refresh_token, settings)
    except auth.AuthError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token") from None
    db.commit()
    return TokenOut(**tokens.__dict__)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: RefreshIn, db: DB) -> None:
    auth.revoke_refresh_token(db, body.refresh_token)
    db.commit()


@router.get("/me", response_model=UserOut)
def me(ctx: Annotated[Ctx, Depends(current_ctx)]) -> UserOut:
    return UserOut.model_validate(ctx.user)
