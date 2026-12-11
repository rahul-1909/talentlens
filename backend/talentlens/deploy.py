"""Start-up for hosts whose managed Postgres gives one user, the table owner (e.g. Render).

The app must not run as the owner, or a forgotten policy would not stop it. So:

    python -m talentlens.deploy api      # migrate as owner, ensure the app role, run the API
    python -m talentlens.deploy worker   # run the Celery worker (with the nightly schedule)
    python -m talentlens.deploy all      # both in one service, for free plans with no workers
    python -m talentlens.deploy cli create-org --name Acme --admin-email a@acme.example

Needs TL_OWNER_DATABASE_URL (the owner's connection string) and TL_APP_DB_PASSWORD. The API
and worker then connect as `talentlens_api`, a login role in `talentlens_app`, which owns
nothing, so row-level security always applies.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

APP_LOGIN = "talentlens_api"
_SAFE_PASSWORD = re.compile(r"^[A-Za-z0-9+/=_.-]{24,200}$")


def sqlalchemy_url(url: str) -> str:
    """Managed hosts hand out postgres:// or postgresql://; SQLAlchemy needs the driver."""
    return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url)


def app_url(owner_url: str, password: str) -> str:
    """The owner's connection string with the app login's credentials instead."""
    parts = urlsplit(sqlalchemy_url(owner_url))
    host = parts.netloc.rsplit("@", 1)[-1]
    netloc = f"{APP_LOGIN}:{quote(password, safe='')}@{host}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def ensure_app_role(owner_url: str, password: str) -> None:
    """Create (or re-key) the app login. Runs after migrations created `talentlens_app`."""
    from sqlalchemy import create_engine, text

    if not _SAFE_PASSWORD.match(password):
        # DDL can't take bind parameters; only allow characters that can't break the quoting.
        raise SystemExit("TL_APP_DB_PASSWORD must be 24+ characters of A-Z a-z 0-9 + / = _ . -")
    engine = create_engine(sqlalchemy_url(owner_url))
    with engine.begin() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": APP_LOGIN}
        ).first()
        verb = "ALTER" if exists else "CREATE"
        conn.execute(text(f"{verb} ROLE {APP_LOGIN} LOGIN PASSWORD '{password}'"))
        conn.execute(text(f"GRANT talentlens_app TO {APP_LOGIN}"))
        conn.execute(text("GRANT USAGE ON SCHEMA public TO talentlens_app"))
    engine.dispose()


def bootstrap_first_org() -> None:
    """Create the first organisation and admin from env, once: hosts without a shell (Render's
    free plan) have no other way. Does nothing if any organisation exists or a value is unset.
    The password comes from TL_BOOTSTRAP_PASSWORD, which the operator sets in the dashboard."""
    from sqlalchemy import func, select

    from talentlens.db.models import Organization
    from talentlens.db.session import get_sessionmaker

    name = os.environ.get("TL_BOOTSTRAP_ORG_NAME", "").strip()
    email = os.environ.get("TL_BOOTSTRAP_ADMIN_EMAIL", "").strip()
    if not (name and email and os.environ.get("TL_BOOTSTRAP_PASSWORD")):
        return
    with get_sessionmaker()() as session:
        if session.scalar(select(func.count()).select_from(Organization)):
            return
    cmd = ["talentlens", "create-org", "--name", name, "--admin-email", email]
    subprocess.run(cmd, check=True)  # noqa: S603, S607 - fixed program, operator's values


def main(argv: list[str]) -> None:
    if (
        len(argv) < 2
        or argv[1] not in {"api", "worker", "all", "cli"}
        or (argv[1] != "cli" and len(argv) != 2)
    ):
        raise SystemExit("usage: python -m talentlens.deploy api | worker | all | cli <args>")
    mode = argv[1]
    owner = os.environ["TL_OWNER_DATABASE_URL"]
    password = os.environ["TL_APP_DB_PASSWORD"]
    backend = Path(__file__).resolve().parents[1]

    if mode in {"api", "all"}:
        env = {**os.environ, "TL_DATABASE_URL": sqlalchemy_url(owner)}
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=backend, env=env, check=True
        )
        ensure_app_role(owner, password)

    os.environ["TL_DATABASE_URL"] = app_url(owner, password)
    if argv[1] == "cli":  # e.g. create the first organisation from the host's shell
        os.execvp("talentlens", ["talentlens", *argv[2:]])  # noqa: S606, S607 - operator args
    if mode in {"api", "all"}:
        bootstrap_first_org()
    port = os.environ.get("PORT", "8000")
    if mode == "all":
        # The worker runs beside the API as a child process; it stops with the service.
        worker = ["celery", "-A", "talentlens.workers.tasks", "worker", "-B", "--loglevel=INFO"]
        worker += ["--concurrency=1", "--schedule=/tmp/celerybeat-schedule"]
        subprocess.Popen(worker)  # noqa: S603, S607 - fixed argv
    if mode in {"api", "all"}:
        # No --proxy-headers: the API computes client IPs itself (TL_TRUSTED_PROXY_HOPS and the
        # web app's signed header), because on a public host X-Forwarded-For can be forged.
        cmd = [
            "uvicorn",
            "talentlens.api.main:app",
            "--no-proxy-headers",
            "--host",
            "0.0.0.0",  # noqa: S104 - inside a container; the platform's proxy is the edge
            "--port",
            port,
            "--workers",
            os.environ.get("TL_API_WORKERS", "1"),  # 512 MB instances: one process
        ]
    else:
        # One worker service, so the nightly retention purge runs inside it (-B).
        cmd = [
            "celery",
            "-A",
            "talentlens.workers.tasks",
            "worker",
            "-B",
            "--loglevel=INFO",
            f"--concurrency={os.environ.get('TL_WORKER_CONCURRENCY', '1')}",
            "--schedule=/tmp/celerybeat-schedule",
        ]
    os.execvp(cmd[0], cmd)  # noqa: S606 - fixed argv, replaces this process


if __name__ == "__main__":
    main(sys.argv)
