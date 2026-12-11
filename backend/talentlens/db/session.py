"""Engine, sessions and tenant context.

Two layers keep one organisation from ever reading another's data:

1. App layer: every tenant query goes through `TenantScope`, which always adds
   `WHERE org_id = :org`. Routes have no other way to load tenant rows.
2. Database layer (Postgres): `bind_tenant` sets `app.org_id` for the transaction and
   row-level security policies (migration 0001) filter on it. A bug in layer 1 still
   returns nothing from another tenant.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from functools import lru_cache
from typing import TypeVar

from sqlalchemy import Engine, create_engine, event, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from talentlens.config import get_settings
from talentlens.db.models import Base

T = TypeVar("T", bound=Base)


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        # Development only. A fresh connection per session (NullPool) instead of a pool:
        # pooled SQLite connections shared across the API's worker threads were closed
        # under one request while another still used them (found by the load test).
        # WAL lets reads run during a write; busy_timeout waits for a lock instead of failing.
        engine = create_engine(
            url, connect_args={"check_same_thread": False, "timeout": 15}, poolclass=NullPool
        )

        @event.listens_for(engine, "connect")
        def _sqlite_setup(dbapi_conn, _record):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")  # SQLite ignores FKs unless asked
            dbapi_conn.execute("PRAGMA journal_mode=WAL")
            dbapi_conn.execute("PRAGMA busy_timeout=15000")

        return engine
    # Postgres: health-checked connections; PgBouncer sits in front in prod. Pool + overflow
    # (40) matches the API's thread pool, so a busy replica never has threads queued behind
    # a smaller connection pool.
    return create_engine(
        url,
        pool_size=20,
        max_overflow=20,
        pool_timeout=10,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


@lru_cache
def get_engine() -> Engine:
    return make_engine(get_settings().database_url)


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def session_scope() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


_SET_TENANT = text("SELECT set_config('app.org_id', :org, true)")


def bind_tenant(session: Session, org_id: uuid.UUID) -> None:
    """Pin the session to one tenant for RLS.

    `set_config(..., true)` lasts one transaction, and workers commit several times. So the
    tenant is kept on the session and re-applied at the start of every transaction by the
    `after_begin` hook below; it is also applied now if a transaction is already open.
    """
    session.info["org_id"] = org_id
    if session.in_transaction() and session.get_bind().dialect.name == "postgresql":
        session.execute(_SET_TENANT, {"org": str(org_id)})


@event.listens_for(Session, "after_begin")
def _apply_tenant(session: Session, _transaction, connection) -> None:
    org_id = session.info.get("org_id")
    if org_id is not None and connection.dialect.name == "postgresql":
        connection.execute(_SET_TENANT, {"org": str(org_id)})


class TenantScope:
    """The only way routes and workers read tenant-owned rows."""

    def __init__(self, session: Session, org_id: uuid.UUID):
        self.session = session
        self.org_id = org_id
        bind_tenant(session, org_id)

    def select(self, model: type[T]):
        return select(model).where(model.org_id == self.org_id)

    def get(self, model: type[T], obj_id: uuid.UUID) -> T | None:
        return self.session.scalar(self.select(model).where(model.id == obj_id))

    def add(self, obj: T) -> T:
        obj.org_id = self.org_id
        self.session.add(obj)
        return obj


def create_all(engine: Engine | None = None) -> None:
    """Dev/test convenience. Production schemas come only from Alembic migrations."""
    Base.metadata.create_all(engine or get_engine())
