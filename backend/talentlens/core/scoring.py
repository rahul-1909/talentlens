"""Hybrid scoring engine.

total = weighted mix of four independent signals, each 0-100:
  skills      deterministic must-have / nice-to-have coverage, discounted when a skill is
              only listed and never used in experience or projects (anti keyword-stuffing)
  semantic    TF-IDF cosine between the JD and the resume (cheap, local, batch-fitted)
  experience  years from dated roles vs the JD minimum (overqualification is never penalised,
              because that would be a proxy for age)
  rubric      LLM judgement of depth, impact and relevance, counted only with verified quotes

If the LLM is unavailable the rubric weight is redistributed and the result is flagged
PARTIAL_SCORE, so the system degrades instead of failing.
"""

from __future__ import annotations

from dataclasses import dataclass

from talentlens.config import ScoringWeights
from talentlens.core.models import (
    Evidence,
    Flag,
    InjectionFinding,
    JobSpec,
    ScoreBreakdown,
    SkillMatch,
)
from talentlens.core.sections import split_sections
from talentlens.core.taxonomy import Taxonomy
from talentlens.core.verifier import quote_in_text
from talentlens.llm.schemas import RubricResult

LISTED_ONLY_CREDIT = 0.5
SEMANTIC_FULL_SCALE = 0.35  # cosine at/above this maps to 100
SHORT_RESUME_CHARS = 600
_CONTEXT_SECTIONS = {"experience", "projects", "summary", "body", "header"}


def _is_list_line(line: str, hit_count: int) -> bool:
    """A comma-separated keyword dump rather than a sentence describing work."""
    return hit_count >= 4 and len(line.split()) / hit_count < 3


def skills_in_prose(text: str, taxonomy: Taxonomy) -> set[str]:
    """Skills mentioned in sentences, ignoring keyword-dump lines."""
    found: set[str] = set()
    for line in text.splitlines():
        hits = taxonomy.find(line)
        if hits and not _is_list_line(line, len(hits)):
            found |= {h.skill for h in hits}
    return found


def match_skills(job: JobSpec, text: str, taxonomy: Taxonomy) -> list[SkillMatch]:
    """For each job skill: is it present, and is it backed by real usage?"""
    listed: dict[str, str] = {}
    in_context: dict[str, str] = {}
    for section in split_sections(text):
        for line in section.text.splitlines():
            hits = taxonomy.find(line)
            if not hits:
                continue
            is_list_line = _is_list_line(line, len(hits))
            for h in hits:
                listed.setdefault(h.skill, line.strip())
                if section.name in _CONTEXT_SECTIONS and not is_list_line:
                    in_context.setdefault(h.skill, line.strip())
    out: list[SkillMatch] = []
    for required, skills in ((True, job.must_have), (False, job.nice_to_have)):
        for skill in skills:
            found = skill in listed
            ctx = skill in in_context
            evidence = in_context.get(skill) or listed.get(skill)
            out.append(
                SkillMatch(
                    skill=skill,
                    required=required,
                    found=found,
                    in_context=ctx,
                    evidence=evidence[:200] if evidence else None,
                )
            )
    return out


def skills_score(matches: list[SkillMatch]) -> float:
    def credit(m: SkillMatch) -> float:
        if not m.found:
            return 0.0
        return 1.0 if m.in_context else LISTED_ONLY_CREDIT

    must = [credit(m) for m in matches if m.required]
    nice = [credit(m) for m in matches if not m.required]
    if must and nice:
        value = 0.8 * (sum(must) / len(must)) + 0.2 * (sum(nice) / len(nice))
    elif must or nice:
        pool = must or nice
        value = sum(pool) / len(pool)
    else:
        value = 0.5  # job lists no recognised skills: stay neutral
    return round(100 * value, 1)


def semantic_score(cosine: float) -> float:
    return round(100 * min(1.0, max(0.0, cosine) / SEMANTIC_FULL_SCALE), 1)


def experience_score(years: float, min_years: float) -> float:
    if min_years <= 0:
        return 100.0 if years > 0 else 70.0
    return round(100 * min(1.0, years / min_years), 1)


@dataclass
class RubricOutcome:
    score: float
    evidence: list[Evidence]
    unverified: int
    summary: str


def score_rubric(result: RubricResult, resume_text: str) -> RubricOutcome:
    """Scale each LLM dimension by the share of its quotes that are verified in the text."""
    evidence: list[Evidence] = []
    unverified = 0
    dim_scores: list[float] = []
    for dim in result.dimensions:
        quotes = dim.evidence_quotes
        verified = [q for q in quotes if quote_in_text(q, resume_text)]
        unverified += len(quotes) - len(verified)
        share = len(verified) / len(quotes) if quotes else 0.0
        dim_scores.append(dim.score * 10 * share)
        evidence += [Evidence(dimension=dim.name, quote=q, verified=q in verified) for q in quotes]
    score = sum(dim_scores) / len(dim_scores) if dim_scores else 0.0
    return RubricOutcome(round(score, 1), evidence, unverified, result.summary)


def combine(breakdown: ScoreBreakdown, weights: ScoringWeights) -> float:
    parts = [
        (breakdown.skills, weights.skills),
        (breakdown.semantic, weights.semantic),
        (breakdown.experience, weights.experience),
    ]
    if breakdown.rubric is not None:
        parts.append((breakdown.rubric, weights.rubric))
    total_weight = sum(w for _, w in parts)
    return round(sum(v * w for v, w in parts) / total_weight, 1)


def assess_flags(
    *,
    matches: list[SkillMatch],
    text: str,
    injection: list[InjectionFinding],
    rubric: RubricOutcome | None,
) -> tuple[list[Flag], float]:
    """Return (flags, confidence 0-1)."""
    flags: list[Flag] = []
    confidence = 1.0
    found = [m for m in matches if m.found]
    listed_only = [m for m in found if not m.in_context]
    if len(listed_only) >= 3 and len(listed_only) >= 0.5 * len(found):
        flags.append(Flag.KEYWORD_STUFFING)
        confidence -= 0.15
    if injection:
        flags.append(Flag.PROMPT_INJECTION)
        confidence -= 0.2
    if len(text) < SHORT_RESUME_CHARS:
        flags.append(Flag.SHORT_RESUME)
        confidence -= 0.2
    if rubric is None:
        flags.append(Flag.PARTIAL_SCORE)
        confidence -= 0.25
    else:
        if rubric.unverified:
            flags.append(Flag.UNVERIFIED_LLM_EVIDENCE)
        verified = sum(e.verified for e in rubric.evidence)
        if verified < 2:
            flags.append(Flag.LOW_EVIDENCE)
            confidence -= 0.2
    return flags, round(max(0.1, confidence), 2)


def recommend(
    total: float, confidence: float, flags: list[Flag], threshold: float, low_confidence: float
) -> str:
    """A recommendation for a human, never an automatic decision."""
    if Flag.PROMPT_INJECTION in flags:
        return "review"
    if total >= threshold and confidence >= low_confidence:
        return "shortlist"
    if total < threshold * 0.6:
        return "not_a_match"
    return "review"


def explain(
    matches: list[SkillMatch], years: float, job: JobSpec, rubric_summary: str | None
) -> str:
    must = [m for m in matches if m.required]
    hit = [m for m in must if m.found]
    used = [m for m in hit if m.in_context]
    missing = [m.skill for m in must if not m.found]
    parts = [f"Matches {len(hit)}/{len(must)} must-have skills ({len(used)} shown in real work)."]
    if missing:
        parts.append(f"Missing: {', '.join(missing)}.")
    listed_only = [m.skill for m in hit if not m.in_context]
    if listed_only:
        parts.append(f"Listed but not demonstrated: {', '.join(listed_only)}.")
    need = f" (role asks for {job.min_years:g}+)" if job.min_years else ""
    parts.append(f"About {years:g} years of relevant experience{need}.")
    if rubric_summary:
        parts.append(rubric_summary.strip())
    return " ".join(parts)
