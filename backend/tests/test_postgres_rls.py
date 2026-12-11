"""Database-level tenant isolation, checked against a real Postgres.

Skipped unless TL_TEST_PG_URL points at a disposable database as a superuser (CI starts one
as a service container). It runs the real migration, then connects the way the API does: as
a non-owner login role that is a member of `talentlens_app`.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

PG_URL = os.environ.get("TL_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="set TL_TEST_PG_URL to run Postgres tests")

if PG_URL:
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.orm import Session

    from talentlens.db.models import AuditLog, Job, Organization, User
    from talentlens.db.session import TenantScope

BACKEND = Path(__file__).resolve().parents[1]
APP_PASSWORD = "rls-test-password"  # noqa: S105 - throwaway CI database


@pytest.fixture(scope="module")
def engines():
    admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    env = {**os.environ, "TL_DATABASE_URL": PG_URL}
    subprocess.run(  # the real migration, not create_all
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True
    )
    with admin.connect() as c:
        c.execute(text("DROP ROLE IF EXISTS talentlens_api_test"))
        c.execute(
            text(
                f"CREATE ROLE talentlens_api_test LOGIN PASSWORD '{APP_PASSWORD}' "
                "IN ROLE talentlens_app"
            )
        )
        c.execute(text("GRANT USAGE ON SCHEMA public TO talentlens_app"))
    app_url = make_url(PG_URL).set(username="talentlens_api_test", password=APP_PASSWORD)
    yield admin, create_engine(app_url)


@pytest.fixture(scope="module")
def two_orgs(engines):
    _, app = engines
    ids = {}
    with Session(app) as s:  # organisations and users are not tenant tables
        for name in ("acme", "globex"):
            org = Organization(name=name)
            s.add(org)
            s.flush()
            user = User(org_id=org.id, email=f"a@{name}.test", password_hash="x", role="admin")
            s.add(user)
            s.flush()
            ids[name] = (org.id, user.id)
        s.commit()
    for name, (org_id, user_id) in ids.items():
        with Session(app) as s:
            scope = TenantScope(s, org_id)
            scope.add(Job(title=name, description="d", spec={}, created_by=user_id))
            s.commit()
    return ids


def test_rls_hides_other_tenants_even_without_a_where_clause(engines, two_orgs):
    _, app = engines
    with Session(app) as s:
        TenantScope(s, two_orgs["acme"][0])
        titles = s.scalars(text("SELECT title FROM jobs")).all()  # raw SQL, no filter
    assert titles == ["acme"]


def test_no_tenant_means_no_rows(engines, two_orgs):
    _, app = engines
    with Session(app) as s:
        assert s.scalars(text("SELECT title FROM jobs")).all() == []


def test_tenant_survives_commits(engines, two_orgs):
    _, app = engines
    with Session(app) as s:
        TenantScope(s, two_orgs["globex"][0])
        s.commit()
        s.commit()
        assert s.scalars(text("SELECT title FROM jobs")).all() == ["globex"]


def test_cannot_write_into_another_tenant(engines, two_orgs):
    _, app = engines
    acme_org, acme_user = two_orgs["acme"]
    globex_org, _ = two_orgs["globex"]
    with Session(app) as s:
        TenantScope(s, acme_org)
        s.add(Job(org_id=globex_org, title="x", description="d", spec={}, created_by=acme_user))
        with pytest.raises(DBAPIError, match="row-level security"):
            s.flush()


def test_audit_log_is_append_only_even_for_the_owner(engines, two_orgs):
    admin, app = engines
    org_id, user_id = two_orgs["acme"]
    with Session(app) as s:
        TenantScope(s, org_id).add(AuditLog(actor_id=user_id, action="test", detail={}))
        s.commit()
        with pytest.raises(DBAPIError):  # the app role has no UPDATE/DELETE grant
            s.execute(text("DELETE FROM audit_log"))
    with admin.connect() as c, pytest.raises(DBAPIError, match="append-only"):
        c.execute(text("UPDATE audit_log SET action = 'tampered'"))
