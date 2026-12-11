"""Test environment. Set before any talentlens import so cached settings pick it up:
a throwaway SQLite DB and file store, tasks run in-process, no LLM."""

import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="talentlens-test-")
os.environ.update(
    {
        "TL_ENV": "test",
        "TL_DATABASE_URL": f"sqlite:///{_tmp}/test.db",
        "TL_STORAGE_DIR": f"{_tmp}/store",
        "TL_TASKS_EAGER": "true",
        "TL_LLM_PROVIDER": "none",
        "TL_JWT_SECRET": "test-secret-0123456789abcdef0123456789",
        "TL_LOG_LEVEL": "WARNING",
    }
)
