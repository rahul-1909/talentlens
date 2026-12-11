"""Role-based access control: roles map to permissions, routes ask for permissions.

Routes never check role names directly, so adding a role is a one-line change here.
"""

from __future__ import annotations

from enum import StrEnum

from talentlens.db.models import Role


class Perm(StrEnum):
    READ = "read"  # jobs, rankings, candidate detail
    JOBS_WRITE = "jobs:write"  # create jobs, confirm requirement lists
    UPLOAD = "batches:write"  # upload resumes
    STAGE = "candidates:stage"  # move a candidate through the pipeline
    USERS_ADMIN = "users:admin"
    AUDIT_READ = "audit:read"
    ERASE = "privacy:erase"  # GDPR right to erasure


ROLE_PERMISSIONS: dict[Role, frozenset[Perm]] = {
    Role.ADMIN: frozenset(Perm),
    Role.RECRUITER: frozenset({Perm.READ, Perm.JOBS_WRITE, Perm.UPLOAD, Perm.STAGE}),
    Role.HIRING_MANAGER: frozenset({Perm.READ, Perm.STAGE}),
    Role.VIEWER: frozenset({Perm.READ, Perm.AUDIT_READ}),  # auditors
}


def allowed(role: Role, perm: Perm) -> bool:
    return perm in ROLE_PERMISSIONS.get(role, frozenset())
