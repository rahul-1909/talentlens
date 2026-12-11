"""Screening pipeline: documents in, ranked and explained candidates out.

    sanitize (injection) -> redact (PII) -> deterministic signals -> LLM rubric (optional,
    parallel, cached) -> verify evidence -> combine -> flags -> recommendation

Pure library code with no web or DB dependency, so the CLI, API workers and the eval
harness all run exactly the same logic.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from talentlens.config import Settings, get_settings
from talentlens.core import scoring
from talentlens.core.injection import scan_and_sanitize
from talentlens.core.models import Flag, JobSpec, ScoreBreakdown, ScoredCandidate
from talentlens.core.parsing import Document
from talentlens.core.redaction import Redactor
from talentlens.core.sections import years_of_experience
from talentlens.core.taxonomy import Taxonomy, default_taxonomy
from talentlens.llm.gateway import LLMGateway
from talentlens.llm.prompts import RUBRIC_PROMPT_VERSION, RUBRIC_SYSTEM, rubric_user_message
from talentlens.llm.providers import LLMError
from talentlens.llm.schemas import RubricResult

log = logging.getLogger("talentlens.pipeline")


@dataclass
class _Prepared:
    doc: Document
    text: str  # sanitized + redacted: the only text any scorer sees
    injection: list
    redaction: object


@dataclass
class Screener:
    settings: Settings = field(default_factory=get_settings)
    taxonomy: Taxonomy = field(default_factory=default_taxonomy)
    gateway: LLMGateway | None = None
    as_of: date | None = None  # fixed "today" for reproducible evals

    def __post_init__(self) -> None:
        self.redactor = Redactor(redact_institutions=self.settings.redact_education_institutions)

    def prepare(self, doc: Document) -> _Prepared:
        clean, findings = scan_and_sanitize(doc.text)
        redacted, report = self.redactor.redact(clean)
        return _Prepared(doc, redacted, findings, report)

    def screen(self, job: JobSpec, documents: Sequence[Document]) -> list[ScoredCandidate]:
        # Duplicate uploads (same bytes) are scored once and flagged.
        seen: dict[str, Document] = {}
        duplicates: set[str] = set()
        unique: list[Document] = []
        for d in documents:
            if d.content_hash in seen:
                duplicates.add(d.content_hash)
                continue
            seen[d.content_hash] = d
            unique.append(d)
        if not unique:
            return []

        prepared = [self.prepare(d) for d in unique]
        cosines = self._semantic(job, [p.text for p in prepared])
        rubrics = self._rubrics(job, prepared)

        results = [
            self._score(job, p, cos, rubric, p.doc.content_hash in duplicates)
            for p, cos, rubric in zip(prepared, cosines, rubrics, strict=True)
        ]
        results.sort(key=lambda c: (c.total, c.confidence), reverse=True)
        return results

    def _semantic(self, job: JobSpec, texts: list[str]) -> list[float]:
        """JD-vs-resume similarity, computed per pair.

        Fitting one vectorizer over the whole batch would make a candidate's score depend
        on who else applied in the same upload. Scoring each pair on its own keeps a score
        stable across batches, which matters for fairness and for re-scoring.
        """
        jd = job.description or " ".join(job.must_have + job.nice_to_have)
        out: list[float] = []
        for text in texts:
            vec = TfidfVectorizer(
                stop_words="english",
                ngram_range=(1, 2),
                sublinear_tf=True,
                token_pattern=r"(?u)\b[\w+#.]{2,}\b",  # noqa: S106 - a regex, not a secret
            )
            matrix = vec.fit_transform([jd, text])
            out.append(float(cosine_similarity(matrix[0], matrix[1])[0][0]))
        return out

    def _rubrics(
        self, job: JobSpec, prepared: list[_Prepared]
    ) -> list[scoring.RubricOutcome | None]:
        if self.gateway is None:
            return [None] * len(prepared)
        gateway = self.gateway

        def run(p: _Prepared) -> scoring.RubricOutcome | None:
            try:
                result, _model = gateway.generate(
                    system=RUBRIC_SYSTEM,
                    user=rubric_user_message(job, p.text),
                    schema=RubricResult,
                    prompt_version=RUBRIC_PROMPT_VERSION,
                )
            except LLMError as exc:
                log.warning(
                    "rubric_unavailable",
                    extra={"candidate": p.doc.content_hash[:12], "error": str(exc)},
                )
                return None
            return scoring.score_rubric(result, p.text)

        with ThreadPoolExecutor(max_workers=self.settings.llm_max_concurrency) as pool:
            return list(pool.map(run, prepared))

    def _score(
        self,
        job: JobSpec,
        p: _Prepared,
        cosine: float,
        rubric: scoring.RubricOutcome | None,
        duplicate: bool,
    ) -> ScoredCandidate:
        matches = scoring.match_skills(job, p.text, self.taxonomy)
        job_skills = set(job.must_have) | set(job.nice_to_have)
        years, _method = years_of_experience(
            p.text,
            self.as_of,
            is_relevant=lambda role: bool(
                scoring.skills_in_prose(role, self.taxonomy) & job_skills
            ),
        )
        breakdown = ScoreBreakdown(
            skills=scoring.skills_score(matches),
            semantic=scoring.semantic_score(cosine),
            experience=scoring.experience_score(years, job.min_years),
            rubric=rubric.score if rubric else None,
        )
        total = scoring.combine(breakdown, self.settings.weights)
        flags, confidence = scoring.assess_flags(
            matches=matches, text=p.text, injection=p.injection, rubric=rubric
        )
        if duplicate:
            flags.append(Flag.DUPLICATE)
        s = self.settings
        return ScoredCandidate(
            candidate_id=p.doc.content_hash[:12],
            source_name=p.doc.name,
            content_hash=p.doc.content_hash,
            total=total,
            confidence=confidence,
            breakdown=breakdown,
            skill_matches=matches,
            years_experience=years,
            evidence=rubric.evidence if rubric else [],
            flags=flags,
            explanation=scoring.explain(matches, years, job, rubric.summary if rubric else None),
            recommendation=scoring.recommend(
                total, confidence, flags, s.shortlist_threshold, s.low_confidence_threshold
            ),
            model_version=self.gateway.model if (self.gateway and rubric) else None,
            prompt_version=RUBRIC_PROMPT_VERSION if rubric else None,
            injection_findings=p.injection,
            redaction=p.redaction,
        )
