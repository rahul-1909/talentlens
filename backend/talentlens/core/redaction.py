"""PII blinding before scoring.

The scorer must never see who the candidate is: name, contact details, gender markers,
age, nationality/marital status, photo references or (configurable) school names.
Everything downstream, including LLM evidence quotes, works on the redacted text.

This is a dependency-free recogniser set that runs anywhere. In the containerised
deployment, Microsoft Presidio can be plugged in through the same `Redactor` interface
for broader NER coverage (Phase 5).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from talentlens.core.models import RedactionReport

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"\b(?:https?://|www\.)\S+|\b(?:linkedin|github|gitlab|twitter|x)\.com/\S+", re.I)
# Every pattern uses [ \t] rather than \s: a match must never cross a line break, or it can
# swallow a section header and silently change how a resume is scored.
_PHONE_CANDIDATE = re.compile(r"(?<![\w])\+?\(?\d[\d \t().-]{8,}\d(?![\w])")
_YEAR_RANGE = re.compile(r"^\(?(19|20)\d{2}\)?[ \t]*[-.]?[ \t]*\(?(19|20)\d{2}\)?$")
_DOB = re.compile(
    r"\b(?:date of birth|dob|born on|born)\b[ \t]*[:\-]?[ \t]*[\w ,/.-]{4,20}"
    r"|\bage[ \t]*[:\-]?[ \t]*\d{2}\b",
    re.I,
)
_PERSONAL = re.compile(
    r"\b(?:gender|sex|marital status|nationality|religion|caste|father'?s name|"
    r"mother'?s name|passport(?: no\.?| number)?)[ \t]*[:\-][ \t]*[^\n]+",
    re.I,
)
_PHOTO = re.compile(r"\b(?:photo|photograph|headshot)\b[^\n]*", re.I)
_GENDERED = re.compile(
    r"\b(?:he|she|him|her|his|hers|himself|herself|"
    r"male|female|man|woman|men|women|boy|girl|wife|husband|mother|father|"
    r"maternity|paternity|sorority|fraternity)\b",
    re.I,
)
_TITLE = re.compile(r"\b(?:Mr|Mrs|Ms|Miss)\b\.?")  # case-sensitive: keeps "MS in CS"
_INSTITUTION = re.compile(
    r"\b(?:[A-Z][\w&.'-]*[ \t]){0,5}(?:University|College|Institute|Polytechnic|Academy|School)"
    r"(?:[ \t](?:of|for)(?:[ \t][A-Z][\w&'-]*){1,5})?"
    r"|\b(?:IIT|NIT|IIIT|BITS|MIT|IISc|Stanford|Harvard|Oxford|Cambridge)\b(?:[ \t][A-Z][a-z]+)?"
)
_LABELED_NAME = re.compile(r"^[ \t]*name[ \t]*[:\-][ \t]*(.+)$", re.I | re.M)
_NAME_LINE = re.compile(r"^[A-Z][a-zA-Z'.-]+(?:\s[A-Z][a-zA-Z'.-]+){1,3}$")
_HEADER_WORDS = {
    "resume",
    "curriculum",
    "vitae",
    "cv",
    "summary",
    "experience",
    "education",
    "skills",
    "projects",
    "profile",
    "objective",
    "contact",
    "certifications",
    "work",
    "professional",
}


@dataclass
class Redactor:
    redact_institutions: bool = True
    extra_names: list[str] = field(default_factory=list)

    def redact(self, text: str) -> tuple[str, RedactionReport]:
        counts: Counter[str] = Counter()

        def sub(pattern: re.Pattern[str], label: str, s: str) -> str:
            new, n = pattern.subn(f"[{label}]", s)
            counts[label] += n
            return new

        names = list(self.extra_names) + self._detect_names(text)
        for name in sorted({n for n in names if len(n) > 2}, key=len, reverse=True):
            text, n = re.compile(rf"\b{re.escape(name)}\b", re.I).subn("[NAME]", text)
            counts["NAME"] += n
            # Individual name parts, case-sensitive so "Will" doesn't erase "will".
            for part in (p for p in name.split() if len(p) > 2):
                text, n = re.compile(rf"\b{re.escape(part)}\b").subn("[NAME]", text)
                counts["NAME"] += n

        text = sub(_EMAIL, "EMAIL", text)
        text = sub(_URL, "URL", text)
        text = sub(_DOB, "AGE", text)
        text = sub(_PERSONAL, "PERSONAL", text)
        text = sub(_PHOTO, "PHOTO", text)
        before = text.count("[PHONE]")
        text = _PHONE_CANDIDATE.sub(self._phone, text)
        counts["PHONE"] += text.count("[PHONE]") - before
        text = sub(_TITLE, "GENDER", text)
        if self.redact_institutions:
            text = sub(_INSTITUTION, "INSTITUTION", text)
        text, n = _GENDERED.subn(self._neutral, text)
        counts["GENDER"] += n
        return text, RedactionReport(counts={k: v for k, v in counts.items() if v})

    @staticmethod
    def _phone(m: re.Match[str]) -> str:
        raw = m.group(0)
        digits = sum(c.isdigit() for c in raw)
        if not 10 <= digits <= 15 or _YEAR_RANGE.match(raw.strip()):
            return raw
        return "[PHONE]"

    @staticmethod
    def _neutral(m: re.Match[str]) -> str:
        word = m.group(0).rstrip(".").lower()
        mapping = {
            "he": "they",
            "she": "they",
            "him": "them",
            "her": "their",
            "his": "their",
            "hers": "theirs",
            "himself": "themself",
            "herself": "themself",
        }
        return mapping.get(word, "[GENDER]")

    @staticmethod
    def _detect_names(text: str) -> list[str]:
        found = [m.group(1).strip() for m in _LABELED_NAME.finditer(text)]
        # Convention: the first non-empty line of a resume is usually the name.
        for line in text.splitlines()[:3]:
            line = line.strip()
            if not line:
                continue
            words = line.split()
            if _NAME_LINE.match(line) and not {w.lower() for w in words} & _HEADER_WORDS:
                found.append(line)
            break
        return found
