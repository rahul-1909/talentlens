"""Domain models shared by every layer (CLI, API, workers, eval)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class Flag(StrEnum):
    PROMPT_INJECTION = "prompt_injection"
    KEYWORD_STUFFING = "keyword_stuffing"
    LOW_EVIDENCE = "low_evidence"
    SHORT_RESUME = "short_resume"
    UNVERIFIED_LLM_EVIDENCE = "unverified_llm_evidence"
    PARTIAL_SCORE = "partial_score"  # LLM unavailable: deterministic parts only
    DUPLICATE = "duplicate"


class JobSpec(BaseModel):
    title: str
    description: str = ""
    must_have: list[str] = Field(default_factory=list)  # canonical skill names
    nice_to_have: list[str] = Field(default_factory=list)
    min_years: float = 0.0


class InjectionFinding(BaseModel):
    kind: str
    detail: str


class RedactionReport(BaseModel):
    counts: dict[str, int] = Field(default_factory=dict)


class Evidence(BaseModel):
    dimension: str
    quote: str
    verified: bool = False


class SkillMatch(BaseModel):
    skill: str
    required: bool
    found: bool
    in_context: bool = False  # used in experience/projects, not only listed
    evidence: str | None = None


class ScoreBreakdown(BaseModel):
    skills: float = 0.0
    semantic: float = 0.0
    experience: float = 0.0
    rubric: float | None = None  # None when the LLM judge did not run


class ScoredCandidate(BaseModel):
    candidate_id: str
    source_name: str
    content_hash: str
    total: float
    confidence: float
    breakdown: ScoreBreakdown
    skill_matches: list[SkillMatch]
    years_experience: float
    evidence: list[Evidence] = Field(default_factory=list)
    flags: list[Flag] = Field(default_factory=list)
    explanation: str = ""
    recommendation: str = "review"  # shortlist | review | not_a_match (never auto-reject)
    model_version: str | None = None
    prompt_version: str | None = None
    injection_findings: list[InjectionFinding] = Field(default_factory=list)
    redaction: RedactionReport = Field(default_factory=RedactionReport)
