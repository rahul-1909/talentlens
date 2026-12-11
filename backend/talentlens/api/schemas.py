"""Request/response contracts. Inputs are strict (unknown fields rejected, sizes capped);
outputs never include password hashes, token hashes or raw resume text."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field

from talentlens.db.models import BatchStatus, Role, Stage, as_utc

# Every timestamp leaves the API as explicit UTC ("...+00:00"). SQLite drops the zone, and a
# browser reads a zone-less ISO string as local time.
UTCDateTime = Annotated[datetime, AfterValidator(as_utc)]

T = TypeVar("T")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth2 token type, not a secret
    expires_in: int


class RefreshIn(Strict):
    refresh_token: str = Field(min_length=20, max_length=200)


class UserCreate(Strict):
    email: EmailStr
    password: str = Field(min_length=12, max_length=200)
    role: Role


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    role: Role
    is_active: bool


class JobCreate(Strict):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(min_length=20, max_length=20_000)


class JobSpecIn(Strict):
    must_have: list[str] = Field(max_length=40)
    nice_to_have: list[str] = Field(default_factory=list, max_length=40)
    min_years: float = Field(default=0, ge=0, le=40)


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    spec: dict
    spec_confirmed: bool
    is_open: bool
    created_at: UTCDateTime


class BatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    job_id: uuid.UUID
    status: BatchStatus
    total: int
    scored: int
    duplicates: int
    errors: list[str]
    llm_cost_usd: float
    created_at: UTCDateTime
    finished_at: UTCDateTime | None


class CandidateSummary(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    display_name: str  # anonymous until a human shortlists the candidate
    stage: Stage
    score_total: float
    confidence: float
    recommendation: str
    flags: list[str]
    explanation: str


class StageEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    from_stage: str
    to_stage: str
    note: str | None
    actor_id: uuid.UUID
    at: UTCDateTime


class CandidateDetail(CandidateSummary):
    breakdown: dict
    skill_matches: list[dict]
    evidence: list[dict]
    years_experience: float
    injection_findings: list[dict]
    hidden_while_scoring: dict[str, int]  # what redaction removed, by kind
    redacted_text: str
    model_version: str | None
    prompt_version: str | None
    history: list[StageEventOut]


class StageChange(Strict):
    to: Stage
    note: str | None = Field(default=None, max_length=2000)


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    target_type: str | None
    target_id: str | None
    detail: dict
    request_id: str | None
    at: UTCDateTime


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
