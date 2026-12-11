"""Structured outputs the LLM must return. Anything that doesn't validate is rejected."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Dimension = Literal["technical_depth", "impact", "role_relevance"]


class RubricDimension(BaseModel):
    name: Dimension
    score: int = Field(ge=0, le=10)
    evidence_quotes: list[str] = Field(
        description="1-3 short quotes copied verbatim from the resume that justify the score",
        max_length=3,
    )
    reasoning: str = Field(description="One or two sentences, no personal attributes")


class RubricResult(BaseModel):
    dimensions: list[RubricDimension]
    summary: str = Field(description="Two sentences a recruiter can read in five seconds")
