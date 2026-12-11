"""Authentication: Argon2id password hashes, short-lived JWT access tokens and rotating
opaque refresh tokens.

- Access tokens live 15 minutes and carry only user id, org id and role.
- Refresh tokens are random, stored as SHA-256 hashes (a DB leak doesn't leak sessions),
  and are single-use: each refresh revokes the old token. Presenting an already-revoked
  token means it was stolen, so every session of that user is revoked.
- Login does the same amount of hashing work whether or not the e-mail exists, so response
  timing doesn't reveal which e-mails have accounts.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from talentlens.config import Settings
from talentlens.db.models import RefreshToken, Role, User, as_utc, utcnow

_hasher = PasswordHasher()  # Argon2id with library-recommended parameters
_DUMMY_HASH = _hasher.hash("timing-equaliser")
ALGORITHM = "HS256"
MIN_PASSWORD_LENGTH = 12


class AuthError(Exception):
    """Generic on purpose: callers must not learn which part of a credential was wrong."""


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: Role


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "bearer"  # noqa: S105 - OAuth2 token type, not a secret


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    return _hasher.hash(password)


def authenticate(session: Session, email: str, password: str) -> User:
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    try:
        _hasher.verify(user.password_hash if user else _DUMMY_HASH, password)
    except (VerifyMismatchError, InvalidHashError):
        raise AuthError("invalid credentials") from None
    if user is None or not user.is_active:
        raise AuthError("invalid credentials")
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = _hasher.hash(password)
    return user


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_tokens(session: Session, user: User, settings: Settings) -> TokenPair:
    now = utcnow()
    ttl = timedelta(minutes=settings.access_token_minutes)
    access = jwt.encode(
        {
            "sub": str(user.id),
            "org": str(user.org_id),
            "role": str(user.role),
            "type": "access",
            "iat": now,
            "exp": now + ttl,
            "jti": uuid.uuid4().hex,
        },
        settings.jwt_secret.get_secret_value(),
        algorithm=ALGORITHM,
    )
    refresh = secrets.token_urlsafe(32)
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=_hash_token(refresh),
            expires_at=now + timedelta(days=settings.refresh_token_days),
        )
    )
    return TokenPair(access, refresh, int(ttl.total_seconds()))


def decode_access_token(token: str, settings: Settings) -> Principal:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],  # pinned: never trust the header's "alg"
            options={"require": ["exp", "sub", "org", "role", "type"]},
        )
    except jwt.PyJWTError:
        raise AuthError("invalid token") from None
    if claims["type"] != "access":
        raise AuthError("invalid token")
    return Principal(uuid.UUID(claims["sub"]), uuid.UUID(claims["org"]), Role(claims["role"]))


def rotate_refresh_token(session: Session, token: str, settings: Settings) -> TokenPair:
    row = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == _hash_token(token)))
    if row is None:
        raise AuthError("invalid token")
    if row.revoked_at is not None:
        # Reuse of a rotated token: assume theft, end every session for this user.
        revoke_all(session, row.user_id)
        session.commit()
        raise AuthError("invalid token")
    if as_utc(row.expires_at) <= utcnow():
        raise AuthError("invalid token")
    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        raise AuthError("invalid token")
    row.revoked_at = utcnow()
    return issue_tokens(session, user, settings)


def revoke_refresh_token(session: Session, token: str) -> None:
    session.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == _hash_token(token), RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


def revoke_all(session: Session, user_id: uuid.UUID) -> None:
    session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
