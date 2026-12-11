"""Platform tests: authentication, roles, tenant isolation, the upload-to-decision flow,
privacy controls and HTTP hardening. Run against SQLite with in-process workers."""

import io
import uuid
import zipfile
from datetime import timedelta

import pytest

pytest.importorskip("fastapi")

import jwt  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from talentlens.api.main import app  # noqa: E402
from talentlens.config import Settings  # noqa: E402
from talentlens.db.models import Base, Candidate, Organization, Role, User, utcnow  # noqa: E402
from talentlens.db.session import get_engine, get_sessionmaker  # noqa: E402
from talentlens.security.auth import hash_password  # noqa: E402
from talentlens.services.screening import purge_expired  # noqa: E402
from talentlens.storage import LocalStore, get_store  # noqa: E402

PASSWORD = "correct-horse-battery-staple"

JD = """Senior Backend Engineer

Requirements:
- 4+ years building backend services in Python
- PostgreSQL and Docker
- REST APIs

Nice to have:
- Kubernetes
"""

STRONG = """Jordan Rivers
jordan.rivers@example.com | +1 415 555 0100

Summary
Backend engineer with 6 years of Python experience.

Experience
Senior Backend Engineer, Acme Corp (2019 - 2025)
- Built REST APIs in Python serving 2M requests a day, backed by PostgreSQL.
- Containerised every service with Docker and ran them on Kubernetes.
- Cut p99 latency by 40% by redesigning the PostgreSQL indexing strategy.

Skills
Python, PostgreSQL, Docker, Kubernetes, REST APIs
"""

WEAK = """Sam Lee
sam.lee@example.com

Experience
Store Manager, Retail Co (2015 - 2025)
- Managed a team of 12 and a weekly budget.

Skills
Python, PostgreSQL, Docker, REST APIs, Kubernetes, Excel
"""


@pytest.fixture(autouse=True)
def fresh_db():
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.state.login_limiter.reset()
    app.state.upload_limiter.reset()
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def make_org(name: str = "Acme") -> dict[Role, str]:
    """An organisation with one user per role. Returns role -> e-mail."""
    with get_sessionmaker()() as s:
        org = Organization(name=name)
        s.add(org)
        s.flush()
        emails = {}
        for role in Role:
            email = f"{role}@{name.lower()}.test"
            s.add(
                User(org_id=org.id, email=email, password_hash=hash_password(PASSWORD), role=role)
            )
            emails[role] = email
        s.commit()
    return emails


def login(client, email: str, password: str = PASSWORD) -> dict:
    r = client.post("/api/v1/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def auth(client, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {login(client, email)['access_token']}"}


def ready_job(client, headers) -> str:
    job = client.post("/api/v1/jobs", json={"title": "Backend", "description": JD}, headers=headers)
    assert job.status_code == 201, job.text
    job_id = job.json()["id"]
    spec = job.json()["spec"]
    r = client.put(
        f"/api/v1/jobs/{job_id}/spec",
        json={
            "must_have": spec["must_have"],
            "nice_to_have": spec["nice_to_have"],
            "min_years": spec["min_years"],
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return job_id


def upload(client, headers, job_id, files: dict[str, bytes]):
    return client.post(
        f"/api/v1/jobs/{job_id}/batches",
        files=[("files", (name, data, "application/octet-stream")) for name, data in files.items()],
        headers=headers,
    )


# ---------------------------------------------------------------- authentication


def test_login_errors_are_generic_and_rate_limited(client):
    users = make_org()
    wrong_pw = client.post(
        "/api/v1/auth/login", data={"username": users[Role.ADMIN], "password": "nope-nope-nope"}
    )
    no_user = client.post(
        "/api/v1/auth/login", data={"username": "ghost@acme.test", "password": "nope-nope-nope"}
    )
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()  # no hint about which e-mails exist

    codes = [
        client.post(
            "/api/v1/auth/login", data={"username": users[Role.ADMIN], "password": "x" * 12}
        ).status_code
        for _ in range(12)
    ]
    assert 429 in codes
    # The account is protected even with the right password while locked out.
    r = client.post(
        "/api/v1/auth/login", data={"username": users[Role.ADMIN], "password": PASSWORD}
    )
    assert r.status_code == 429


def test_refresh_tokens_rotate_and_reuse_revokes_everything(client):
    users = make_org()
    first = login(client, users[Role.RECRUITER])
    second = client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert second.status_code == 200
    # The old token was single-use. Replaying it looks like theft...
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert replay.status_code == 401
    # ...so the legitimate newer token is revoked too.
    newer = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": second.json()["refresh_token"]}
    )
    assert newer.status_code == 401


def test_logout_revokes_refresh_token(client):
    users = make_org()
    tokens = login(client, users[Role.VIEWER])
    assert (
        client.post(
            "/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 204
    )
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401


@pytest.mark.parametrize("attack", ["forged", "alg_none", "expired", "garbage"])
def test_tampered_access_tokens_are_rejected(client, attack):
    users = make_org()
    real = jwt.decode(
        login(client, users[Role.ADMIN])["access_token"], options={"verify_signature": False}
    )
    if attack == "forged":
        token = jwt.encode({**real, "role": "admin"}, "attacker-key-0123456789abcdef0123", "HS256")
    elif attack == "alg_none":
        token = jwt.encode(real, None, algorithm="none")
    elif attack == "expired":
        secret = "test-secret-0123456789abcdef0123456789"
        token = jwt.encode({**real, "exp": utcnow() - timedelta(minutes=1)}, secret, "HS256")
    else:
        token = "not.a.token"
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_deactivated_user_loses_access_immediately(client):
    users = make_org()
    admin = auth(client, users[Role.ADMIN])
    recruiter = auth(client, users[Role.RECRUITER])
    assert client.get("/api/v1/auth/me", headers=recruiter).status_code == 200
    me = {u["email"]: u["id"] for u in client.get("/api/v1/users", headers=admin).json()}
    r = client.post(f"/api/v1/users/{me[users[Role.RECRUITER]]}/deactivate", headers=admin)
    assert r.status_code == 200
    # The 15-minute access token is still unexpired, but the DB check wins.
    assert client.get("/api/v1/auth/me", headers=recruiter).status_code == 401


def test_weak_passwords_are_refused(client):
    users = make_org()
    admin = auth(client, users[Role.ADMIN])
    r = client.post(
        "/api/v1/users",
        json={"email": "new@acme.test", "password": "short", "role": "recruiter"},
        headers=admin,
    )
    assert r.status_code == 422


# ---------------------------------------------------------------- roles


@pytest.mark.parametrize(
    ("role", "method", "path", "expected"),
    [
        (Role.VIEWER, "post", "/api/v1/jobs", 403),
        (Role.HIRING_MANAGER, "post", "/api/v1/jobs", 403),
        (Role.RECRUITER, "get", "/api/v1/audit", 403),
        (Role.RECRUITER, "get", "/api/v1/users", 403),
        (Role.VIEWER, "get", "/api/v1/audit", 200),
        (Role.ADMIN, "get", "/api/v1/users", 200),
        (Role.HIRING_MANAGER, "get", "/api/v1/jobs", 200),
    ],
)
def test_role_permissions(client, role, method, path, expected):
    users = make_org()
    body = {"json": {"title": "Backend", "description": JD}} if method == "post" else {}
    r = getattr(client, method)(path, headers=auth(client, users[role]), **body)
    assert r.status_code == expected


def test_unauthenticated_requests_are_rejected(client):
    for path in ("/api/v1/jobs", "/api/v1/audit", "/api/v1/users", "/api/v1/auth/me"):
        assert client.get(path).status_code == 401


# ---------------------------------------------------------------- tenant isolation


def test_one_organisation_cannot_see_or_touch_anothers_data(client):
    acme = make_org("Acme")
    globex = make_org("Globex")
    a = auth(client, acme[Role.ADMIN])
    g = auth(client, globex[Role.ADMIN])

    job_id = ready_job(client, a)
    batch = upload(client, a, job_id, {"strong.txt": STRONG.encode()}).json()
    cand = client.get(f"/api/v1/jobs/{job_id}/candidates", headers=a).json()["items"][0]

    # Same answer as "doesn't exist": no confirmation that the ID is real.
    assert client.get(f"/api/v1/jobs/{job_id}", headers=g).status_code == 404
    assert client.get(f"/api/v1/batches/{batch['id']}", headers=g).status_code == 404
    assert client.get(f"/api/v1/candidates/{cand['id']}", headers=g).status_code == 404
    assert client.get(f"/api/v1/jobs/{job_id}/candidates", headers=g).json()["total"] == 0
    assert (
        client.post(
            f"/api/v1/candidates/{cand['id']}/stage", json={"to": "shortlisted"}, headers=g
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/candidates/{cand['id']}", headers=g).status_code == 404
    assert upload(client, g, job_id, {"x.txt": STRONG.encode()}).status_code == 404
    assert client.get("/api/v1/jobs", headers=g).json() == []
    assert all(
        e["action"] != "batch.scored"
        for e in client.get("/api/v1/audit", headers=g).json()["items"]
    )
    # And the admin of one org can't deactivate users of another.
    acme_users = client.get("/api/v1/users", headers=a).json()
    r = client.post(f"/api/v1/users/{acme_users[0]['id']}/deactivate", headers=g)
    assert r.status_code == 404


# ---------------------------------------------------------------- end to end


def test_full_flow_from_upload_to_human_decision(client):
    users = make_org()
    rec = auth(client, users[Role.RECRUITER])

    job = client.post("/api/v1/jobs", json={"title": "Backend", "description": JD}, headers=rec)
    job_id = job.json()["id"]
    assert set(job.json()["spec"]["must_have"]) >= {"Python", "PostgreSQL", "Docker"}
    # Nothing is scored until a human has checked the machine's reading of the JD.
    assert upload(client, rec, job_id, {"a.txt": STRONG.encode()}).status_code == 409
    ready_job_id = job_id
    client.put(
        f"/api/v1/jobs/{ready_job_id}/spec",
        json={
            "must_have": ["python", "postgres", "docker", "REST APIs"],
            "nice_to_have": ["k8s"],
            "min_years": 4,
        },
        headers=rec,
    ).raise_for_status()
    spec = client.get(f"/api/v1/jobs/{job_id}", headers=rec).json()["spec"]
    assert spec["must_have"] == ["Python", "PostgreSQL", "Docker", "REST APIs"]  # aliases resolved
    assert spec["nice_to_have"] == ["Kubernetes"]

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("weak.txt", WEAK)
        z.writestr("copy-of-strong.txt", STRONG)
    r = upload(
        client,
        rec,
        job_id,
        {
            "jordan_rivers.txt": STRONG.encode(),
            "more.zip": archive.getvalue(),
            "evil.pdf": b"MZ\x90\x00 this is really an executable",
        },
    )
    assert r.status_code == 202, r.text
    batch = client.get(f"/api/v1/batches/{r.json()['id']}", headers=rec).json()
    assert client.get(f"/api/v1/jobs/{job_id}/batches", headers=rec).json()[0]["id"] == batch["id"]
    assert batch["status"] == "done"
    assert (batch["scored"], batch["duplicates"], len(batch["errors"])) == (2, 1, 1)

    ranking = client.get(f"/api/v1/jobs/{job_id}/candidates", headers=rec).json()
    assert ranking["total"] == 2
    top, bottom = ranking["items"]
    assert top["score_total"] > bottom["score_total"] + 20
    assert top["recommendation"] == "shortlist"
    assert bottom["recommendation"] != "shortlist"
    # Blind review: no names, no file names before a human shortlists.
    for c in ranking["items"]:
        assert c["display_name"].startswith("Candidate ")
        assert "Jordan" not in str(c) and "jordan" not in str(c)

    detail = client.get(f"/api/v1/candidates/{top['id']}", headers=rec).json()
    assert detail["breakdown"]["skills"] > 0
    assert "jordan.rivers@example.com" not in detail["redacted_text"]
    assert "Jordan" not in detail["redacted_text"]
    assert "Kubernetes" in [m["skill"] for m in detail["skill_matches"] if m["found"]]

    # The original file shows identity: locked until shortlisted.
    assert client.get(f"/api/v1/candidates/{top['id']}/file", headers=rec).status_code == 403
    moved = client.post(
        f"/api/v1/candidates/{top['id']}/stage",
        json={"to": "shortlisted", "note": "Strong PostgreSQL depth"},
        headers=rec,
    )
    assert moved.status_code == 200
    assert moved.json()["display_name"] == "jordan_rivers.txt"
    f = client.get(f"/api/v1/candidates/{top['id']}/file", headers=rec)
    assert f.status_code == 200 and f.content == STRONG.encode()
    assert f.headers["content-disposition"].startswith("attachment")

    # Pipeline moves must make sense.
    bad = client.post(f"/api/v1/candidates/{top['id']}/stage", json={"to": "hired"}, headers=rec)
    assert bad.status_code == 409
    history = client.get(f"/api/v1/candidates/{top['id']}", headers=rec).json()["history"]
    assert [(h["from_stage"], h["to_stage"]) for h in history] == [("new", "shortlisted")]

    # Uploading the same resume again doesn't create or re-score a candidate.
    again = upload(client, rec, job_id, {"resend.txt": STRONG.encode()}).json()
    again = client.get(f"/api/v1/batches/{again['id']}", headers=rec).json()
    assert (again["scored"], again["duplicates"]) == (0, 1)

    # Everything above left an audit trail.
    auditor = auth(client, users[Role.VIEWER])
    actions = [
        e["action"] for e in client.get("/api/v1/audit?limit=500", headers=auditor).json()["items"]
    ]
    for expected in (
        "job.created",
        "job.spec_confirmed",
        "batch.uploaded",
        "batch.scored",
        "candidate.viewed",
        "candidate.stage_changed",
        "candidate.file_downloaded",
    ):
        assert expected in actions
    stage_event = next(
        e
        for e in client.get("/api/v1/audit?action=candidate.stage_changed", headers=auditor).json()[
            "items"
        ]
    )
    assert stage_event["detail"]["system_recommendation"] == "shortlist"
    assert stage_event["request_id"]


def test_right_to_erasure_removes_data_and_keeps_a_tombstone(client):
    users = make_org()
    admin = auth(client, users[Role.ADMIN])
    job_id = ready_job(client, admin)
    upload(client, admin, job_id, {"a.txt": STRONG.encode()})
    cand = client.get(f"/api/v1/jobs/{job_id}/candidates", headers=admin).json()["items"][0]
    with get_sessionmaker()() as s:
        key = s.get(Candidate, uuid.UUID(cand["id"])).storage_key

    recruiter = auth(client, users[Role.RECRUITER])
    assert client.delete(f"/api/v1/candidates/{cand['id']}", headers=recruiter).status_code == 403
    assert client.delete(f"/api/v1/candidates/{cand['id']}", headers=admin).status_code == 204

    assert client.get(f"/api/v1/candidates/{cand['id']}", headers=admin).status_code == 404
    with pytest.raises(FileNotFoundError):
        get_store().get(key)
    log = client.get(f"/api/v1/audit?target_id={cand['id']}", headers=admin).json()["items"]
    erased = [e for e in log if e["action"] == "candidate.erased"]
    assert erased and erased[0]["detail"] == {"reason": "candidate_request"}
    assert "Jordan" not in str(log)


def test_retention_policy_purges_expired_candidates(client):
    users = make_org()
    admin = auth(client, users[Role.ADMIN])
    job_id = ready_job(client, admin)
    upload(client, admin, job_id, {"a.txt": STRONG.encode(), "b.txt": WEAK.encode()})
    with get_sessionmaker()() as s:
        oldest = s.query(Candidate).first()
        oldest.delete_after = utcnow() - timedelta(days=1)
        s.commit()
        assert purge_expired(s, get_store()) == 1
    assert client.get(f"/api/v1/jobs/{job_id}/candidates", headers=admin).json()["total"] == 1


def test_upload_rules(client):
    users = make_org()
    rec = auth(client, users[Role.RECRUITER])
    job_id = ready_job(client, rec)
    hm = auth(client, users[Role.HIRING_MANAGER])
    assert upload(client, hm, job_id, {"a.txt": STRONG.encode()}).status_code == 403
    too_many = {f"r{i}.txt": b"x" for i in range(201)}
    assert upload(client, rec, job_id, too_many).status_code == 422


# ---------------------------------------------------------------- HTTP hardening


def test_security_headers_and_request_ids(client):
    r = client.get("/healthz", headers={"X-Request-ID": "abc-123"})
    assert r.headers["x-request-id"] == "abc-123"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
    # A header injection attempt is replaced, not echoed.
    r = client.get("/healthz", headers={"X-Request-ID": 'x" onload=alert(1)'})
    assert r.headers["x-request-id"] != 'x" onload=alert(1)'
    assert len(r.headers["x-request-id"]) == 32


def test_oversized_request_is_refused_before_reading(client):
    r = client.post(
        "/api/v1/auth/login",
        content=b"x",
        headers={
            "content-length": str(10**12),
            "content-type": "application/x-www-form-urlencoded",
        },
    )
    assert r.status_code == 413


def test_unknown_fields_are_rejected(client):
    users = make_org()
    rec = auth(client, users[Role.RECRUITER])
    r = client.post(
        "/api/v1/jobs",
        json={"title": "Backend", "description": JD, "org_id": str(uuid.uuid4())},
        headers=rec,
    )
    assert r.status_code == 422  # can't smuggle an org_id (or anything else) in


def test_unexpected_errors_return_a_quotable_request_id_and_no_details(client):
    from fastapi.testclient import TestClient

    @client.app.get("/boom-test")
    def boom():
        raise RuntimeError("secret internals")

    c = TestClient(client.app, raise_server_exceptions=False)
    r = c.get("/boom-test", headers={"x-request-id": "support-ticket-42"})
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal error", "request_id": "support-ticket-42"}
    assert "secret" not in r.text


def test_readiness_probe(client):
    assert client.get("/readyz").json() == {"status": "ready", "checks": {"database": "ok"}}


def test_rate_limits_are_shared_across_replicas_through_redis():
    import fakeredis

    from talentlens.security.ratelimit import RateLimiter

    server = fakeredis.FakeServer()
    replica_a = RateLimiter(3, 60, redis=fakeredis.FakeRedis(server=server))
    replica_b = RateLimiter(3, 60, redis=fakeredis.FakeRedis(server=server))
    results = [
        replica_a.hit("login:acct:x"),
        replica_b.hit("login:acct:x"),
        replica_a.hit("login:acct:x"),
        replica_b.hit("login:acct:x"),
    ]
    assert results == [True, True, True, False]  # 4th attempt blocked on either replica
    keys = list(fakeredis.FakeRedis(server=server).scan_iter("rl:*"))
    assert keys and all(fakeredis.FakeRedis(server=server).ttl(k) > 0 for k in keys)


def test_rate_limit_falls_back_to_local_when_redis_is_down():
    from talentlens.security.ratelimit import RateLimiter

    class Down:
        def pipeline(self, **_):
            raise ConnectionError("redis is down")

    limiter = RateLimiter(2, 60, redis=Down())
    assert [limiter.hit("k") for _ in range(3)] == [True, True, False]


def test_metrics_are_counted_and_free_of_tenant_data(client):
    users = make_org()
    rec = auth(client, users[Role.RECRUITER])
    job_id = ready_job(client, rec)
    upload(client, rec, job_id, {"jordan.txt": STRONG.encode(), "sam.txt": WEAK.encode()})
    cand = client.get(f"/api/v1/jobs/{job_id}/candidates", headers=rec).json()["items"][0]
    client.get(f"/api/v1/candidates/{cand['id']}", headers=rec)
    client.post("/api/v1/auth/login", data={"username": "x@y.test", "password": "wrong-password"})

    text = client.get("/metrics").text
    assert 'route="/api/v1/candidates/{candidate_id}"' in text  # template, not the raw ID
    assert "tl_resumes_total" in text and 'outcome="scored"' in text
    assert 'tl_login_failures_total{reason="bad_credentials"}' in text
    for secret in (cand["id"], job_id, "jordan", "Jordan", users[Role.RECRUITER]):
        assert secret not in text


def test_metrics_endpoint_can_require_a_token():
    from talentlens.api.main import create_app

    locked = create_app(Settings(metrics_token="scrape-token-123", tasks_eager=True))
    with TestClient(locked) as c:
        assert c.get("/metrics").status_code == 401
        assert c.get("/metrics", headers={"Authorization": "Bearer nope"}).status_code == 401
        ok = c.get("/metrics", headers={"Authorization": "Bearer scrape-token-123"})
        assert ok.status_code == 200 and "tl_http_requests_total" in ok.text


def test_prod_refuses_insecure_configuration():
    with pytest.raises(ValueError, match="TL_JWT_SECRET"):
        Settings(
            env="prod",
            database_url="postgresql+psycopg://db/x",
            tasks_eager=False,
            jwt_secret="dev-only-insecure-secret-change-me-0000",
        )
    with pytest.raises(ValueError, match="SQLite"):
        Settings(env="prod", jwt_secret="z" * 40, database_url="sqlite:///x.db")


def test_storage_keys_cannot_escape_the_store(tmp_path):
    store = LocalStore(str(tmp_path))
    for key in ("../../etc/passwd", "a/b/c", "..\\..\\x", f"{uuid.uuid4()}/{uuid.uuid4()}/../x"):
        with pytest.raises(ValueError):
            store.put(key, b"x")


def test_timestamps_are_explicit_utc(client):
    users = make_org()
    admin = auth(client, users[Role.ADMIN])
    job_id = ready_job(client, admin)
    created = client.get(f"/api/v1/jobs/{job_id}", headers=admin).json()["created_at"]
    assert created.endswith(("+00:00", "Z"))  # SQLite drops the zone; the API must not


def test_monthly_llm_budget_is_enforced_per_organisation(client):
    from talentlens.core.pipeline import Screener
    from talentlens.db.models import Batch
    from talentlens.llm.gateway import LLMGateway
    from talentlens.llm.providers import FakeProvider
    from talentlens.llm.schemas import RubricDimension, RubricResult
    from talentlens.services.screening import process_batch
    from talentlens.storage import new_key

    def judge(user, schema):
        dims = [
            RubricDimension(name=n, score=7, evidence_quotes=[], reasoning="ok")
            for n in ("technical_depth", "impact", "role_relevance")
        ]
        return RubricResult(dimensions=dims, summary="ok")

    users = make_org()
    rec = auth(client, users[Role.RECRUITER])
    job_id = ready_job(client, rec)
    settings = Settings()
    with get_sessionmaker()() as s:
        org = s.query(Organization).one()
        org.llm_monthly_budget_usd = 1.0
        user = s.query(User).filter_by(email=users[Role.RECRUITER]).one()

        def run(text: str) -> tuple[Batch, FakeProvider]:
            batch = Batch(org_id=org.id, job_id=uuid.UUID(job_id), created_by=user.id, files=[])
            s.add(batch)
            s.flush()
            key = new_key(org.id, batch.id)
            get_store().put(key, text.encode())
            batch.files = [{"key": key, "name": "r.txt"}]
            s.commit()
            provider = FakeProvider(judge)
            gw = LLMGateway(provider=provider, model="claude-opus-5-5", budget_usd=25)
            out = process_batch(s, org.id, batch.id, get_store(), settings, Screener(gateway=gw))
            return out, provider

        first, p1 = run(STRONG)
        assert p1.calls == 1 and first.llm_cost_usd > 0  # under budget: the judge ran

        # Pretend the org already spent its month's budget.
        first.llm_cost_usd = 1.0
        s.commit()
        second, p2 = run(WEAK)
        assert p2.calls == 0  # no spend past the cap
        cand = s.query(Candidate).filter_by(batch_id=second.id).one()
        assert "partial_score" in cand.flags  # scored anyway, and says so
    admin = auth(client, users[Role.ADMIN])
    scored = client.get("/api/v1/audit?action=batch.scored", headers=admin).json()["items"]
    assert scored[0]["detail"]["llm_skipped"] == "monthly_budget"


def test_database_file_store_round_trip(client):
    import uuid as _uuid

    from talentlens.db.models import Organization
    from talentlens.db.session import get_sessionmaker
    from talentlens.storage import DbStore, new_key

    with get_sessionmaker()() as s:
        org = Organization(name="Files Co")
        s.add(org)
        s.commit()
        org_id = org.id
    store = DbStore()
    key = new_key(org_id, _uuid.uuid4())
    store.put(key, b"%PDF-1.7 resume bytes")
    assert store.get(key) == b"%PDF-1.7 resume bytes"
    store.delete(key)
    with pytest.raises(FileNotFoundError):
        store.get(key)
    with pytest.raises(ValueError):
        store.get("../../etc/passwd")


def test_client_ip_for_rate_limits_cannot_be_spoofed():
    from starlette.requests import Request

    from talentlens.api.routers.auth import _client_ip

    def req(headers: dict[str, str]) -> Request:
        raw = [(k.encode(), v.encode()) for k, v in headers.items()]
        return Request({"type": "http", "headers": raw, "client": ("10.0.0.9", 1234)})

    public = Settings(proxy_secret="s3cret-shared-with-web", trusted_proxy_hops=1)
    # The web app vouches for the user's IP with the shared secret.
    assert (
        _client_ip(
            req({"x-tl-client-ip": "203.0.113.7", "x-tl-proxy-key": "s3cret-shared-with-web"}),
            public,
        )
        == "203.0.113.7"
    )
    # Without the secret, the header is ignored; the proxy-appended address counts.
    spoof = {
        "x-tl-client-ip": "1.1.1.1",
        "x-tl-proxy-key": "guess",
        "x-forwarded-for": "6.6.6.6, 198.51.100.4",
    }
    assert _client_ip(req(spoof), public) == "198.51.100.4"
    # Private deployments (compose): the socket peer, as rewritten by uvicorn's proxy headers.
    assert _client_ip(req(spoof), Settings()) == "10.0.0.9"


def test_deploy_builds_the_app_role_url_from_the_owner_url():
    from talentlens.deploy import app_url, sqlalchemy_url

    owner = "postgres://owner:ownerpw@dpg-abc.internal:5432/talentlens"
    assert sqlalchemy_url(owner).startswith("postgresql+psycopg://owner:")
    url = app_url(owner, "p+ss/word=with_symbols-1234567890")
    assert url == (
        "postgresql+psycopg://talentlens_api:p%2Bss%2Fword%3Dwith_symbols-1234567890"
        "@dpg-abc.internal:5432/talentlens"
    )
    assert "owner" not in url


def test_first_org_bootstrap_runs_only_once_and_only_when_configured(client, monkeypatch):
    import subprocess

    from talentlens import deploy
    from talentlens.db.models import Organization
    from talentlens.db.session import get_sessionmaker

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    for k in ("TL_BOOTSTRAP_ORG_NAME", "TL_BOOTSTRAP_ADMIN_EMAIL", "TL_BOOTSTRAP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    deploy.bootstrap_first_org()  # nothing configured
    assert calls == []

    monkeypatch.setenv("TL_BOOTSTRAP_ORG_NAME", "Acme")
    monkeypatch.setenv("TL_BOOTSTRAP_ADMIN_EMAIL", "admin@acme.example")
    monkeypatch.setenv("TL_BOOTSTRAP_PASSWORD", "a-long-operator-chosen-password")
    with get_sessionmaker()() as s:
        empty = s.query(Organization).count() == 0
    if empty:
        deploy.bootstrap_first_org()
        assert calls[0][:2] == ["talentlens", "create-org"]
        calls.clear()
        with get_sessionmaker()() as s:
            s.add(Organization(name="Acme"))
            s.commit()
    deploy.bootstrap_first_org()  # an organisation exists: never create another
    assert calls == []
