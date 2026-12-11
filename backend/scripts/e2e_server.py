"""Start a throwaway API for end-to-end tests: fresh SQLite DB and file store, migrations
applied, one organisation with a user per role. Never used outside tests.

    python scripts/e2e_server.py --port 8100
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

USERS = {  # test-only accounts; mirrored in frontend/e2e/fixtures.ts
    "admin": "e2e-admin@talentlens.test",
    "recruiter": "e2e-recruiter@talentlens.test",
    "hiring_manager": "e2e-manager@talentlens.test",
}
PASSWORD = "e2e-password-not-secret"  # noqa: S105 - throwaway test database


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="talentlens-e2e-"))
    os.environ.update(
        {
            "TL_ENV": "test",
            "TL_DATABASE_URL": f"sqlite:///{tmp.as_posix()}/e2e.db",
            "TL_STORAGE_DIR": str(tmp / "store"),
            "TL_TASKS_EAGER": "true",
            "TL_LLM_PROVIDER": "none",
            "TL_JWT_SECRET": "e2e-only-secret-0123456789abcdefghijkl",
            "TL_LOG_LEVEL": "WARNING",
        }
    )
    backend = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=backend, check=True)

    from talentlens.db.models import Organization, Role, User
    from talentlens.db.session import get_sessionmaker
    from talentlens.security.auth import hash_password

    with get_sessionmaker()() as s:
        org = Organization(name="E2E Co")
        s.add(org)
        s.flush()
        pw = hash_password(PASSWORD)
        for role, email in USERS.items():
            s.add(User(org_id=org.id, email=email, password_hash=pw, role=Role(role)))
        s.commit()

    import uvicorn

    uvicorn.run(
        "talentlens.api.main:app",
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
