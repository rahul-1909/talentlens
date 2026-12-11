"""Taxonomy, sections/experience, JD parsing and evidence verification."""

from datetime import date

import pytest

from talentlens.core.jd import parse_job_description
from talentlens.core.sections import split_sections, years_of_experience
from talentlens.core.taxonomy import default_taxonomy
from talentlens.core.verifier import quote_in_text

TAX = default_taxonomy()


class TestTaxonomy:
    @pytest.mark.parametrize(
        "text,skill",
        [
            ("deployed on k8s", "Kubernetes"),
            ("ran EKS clusters", "Kubernetes"),
            ("C++ and C# services", "C++"),
            ("C++ and C# services", "C#"),
            ("Node.js backend.", "Node.js"),
            ("used sklearn", "scikit-learn"),
            ("fine tuning with LoRA", "Fine-tuning"),
            ("wrote Golang", "Go"),
            ("services in Go and Rust", "Go"),
            ("Postgres DBA", "PostgreSQL"),
            # multi-word aliases (regression: these once silently never matched)
            ("building production REST APIs in Python", "REST APIs"),
            ("owned database design", "Database Design"),
            ("applied machine learning", "Machine Learning"),
            ("Natural-Language Processing", "NLP"),
            ("ran a Spring Boot service", "Spring Boot"),
        ],
    )
    def test_aliases_resolve_to_canonical(self, text, skill):
        assert skill in TAX.skills_in(text)

    def test_every_alias_in_the_taxonomy_matches_itself(self):
        import json
        from importlib import resources

        raw = resources.files("talentlens.core").joinpath("data/skills.json").read_text("utf-8")
        for canon, aliases in json.loads(raw).items():
            if canon.startswith("_"):
                continue
            for alias in aliases:
                assert canon in TAX.skills_in(f"used {alias.lstrip('=')} daily"), (canon, alias)

    @pytest.mark.parametrize(
        "text,skill",
        [
            ("the rest of the team", "REST APIs"),
            ("we go to market fast", "Go"),
            ("spring 2021 semester", "Spring Boot"),
            ("javascript", "Java"),
        ],
    )
    def test_common_words_are_not_skills(self, text, skill):
        assert skill not in TAX.skills_in(text)

    def test_resolve_free_text(self):
        assert TAX.resolve("k8s") == "Kubernetes"
        assert TAX.resolve("Kubernetes") == "Kubernetes"
        assert TAX.resolve("basket weaving") is None


class TestExperience:
    AS_OF = date(2026, 12, 1)

    def test_sections_detected(self):
        names = [s.name for s in split_sections("Jo\nSummary\nhi\nWork Experience\nx\nSKILLS:\ny")]
        assert names == ["header", "summary", "experience", "skills"]

    def test_overlapping_roles_are_merged_and_education_ignored(self):
        text = (
            "Experience\nA | Jan 2020 - Dec 2021\nB | Jun 2021 - Present\n"
            "Education\nBSc | 2014 - 2018\n"
        )
        years, method = years_of_experience(text, self.AS_OF)
        assert method == "dates" and years == pytest.approx(7.0, abs=0.1)

    def test_only_relevant_roles_count_when_filtered(self):
        text = (
            "Experience\nEngineer | Jan 2023 - Present\n- Built APIs in Python\n"
            "Store Manager | Jan 2010 - Dec 2022\n- Managed 14 associates\n"
        )
        rel = lambda role: "Python" in TAX.skills_in(role)  # noqa: E731
        assert years_of_experience(text, self.AS_OF)[0] > 15
        assert years_of_experience(text, self.AS_OF, rel)[0] == pytest.approx(4.0, abs=0.1)

    def test_claim_used_only_without_dates(self):
        assert years_of_experience("Summary\n5+ years of backend experience")[0] == 5.0


class TestJobDescription:
    def test_must_and_nice_are_separated(self):
        jd = (
            "About us\nWe use Figma.\nRequirements\n- 4+ years with Python and Django\n"
            "- PostgreSQL; Redis is a plus\nNice to have\n- Kubernetes\n"
        )
        job = parse_job_description("Backend", jd)
        assert job.must_have == ["Python", "Django", "PostgreSQL"]
        assert set(job.nice_to_have) == {"Redis", "Kubernetes", "Figma"}
        assert job.min_years == 4

    def test_unstructured_jd_treats_all_skills_as_required(self):
        job = parse_job_description("X", "Looking for a React and TypeScript developer.")
        assert job.must_have == ["React", "TypeScript"] and job.min_years == 0


class TestVerifier:
    TEXT = "Built the billing API in FastAPI, cutting p95 latency by 40%.\nLed 3 engineers."

    def test_verbatim_and_normalised_quotes_pass(self):
        assert quote_in_text("cutting p95 latency by 40%", self.TEXT)
        assert quote_in_text("built  the BILLING api", self.TEXT)
        assert quote_in_text("Built the billing API ... latency by 40%", self.TEXT)

    def test_fabricated_or_trivial_quotes_fail(self):
        assert not quote_in_text("cutting p95 latency by 90%", self.TEXT)
        assert not quote_in_text("Led 30 engineers", self.TEXT)
        assert not quote_in_text("API", self.TEXT)  # too short to be evidence
        assert not quote_in_text("latency by 40% ... Built the billing", self.TEXT)  # order matters
