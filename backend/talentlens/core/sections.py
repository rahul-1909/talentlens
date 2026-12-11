"""Resume structure: split into sections and compute years of experience from dates."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

_HEADERS: dict[str, tuple[str, ...]] = {
    "summary": ("summary", "profile", "objective", "about me", "professional summary"),
    "experience": (
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "employment history",
        "work history",
        "internships",
        "internship",
    ),
    "projects": ("projects", "personal projects", "academic projects", "key projects"),
    "skills": (
        "skills",
        "technical skills",
        "core skills",
        "technologies",
        "tech stack",
        "core competencies",
        "tools",
    ),
    "education": ("education", "academics", "academic background", "qualifications"),
    "certifications": ("certifications", "certificates", "courses", "awards", "achievements"),
}
_HEADER_LOOKUP = {alias: key for key, aliases in _HEADERS.items() for alias in aliases}


@dataclass(frozen=True)
class Section:
    name: str
    start: int  # char offset in the text
    end: int
    text: str


def split_sections(text: str) -> list[Section]:
    """Return sections in order. Text before the first header is 'header'."""
    marks: list[tuple[int, str, int]] = []  # (header_start, name, body_start)
    offset = 0
    for line in text.splitlines(keepends=True):
        key = re.sub(r"[^a-z ]", "", line.lower()).strip()
        if len(line.strip()) <= 40 and key in _HEADER_LOOKUP:
            marks.append((offset, _HEADER_LOOKUP[key], offset + len(line)))
        offset += len(line)
    if not marks:
        return [Section("body", 0, len(text), text)]
    sections = [Section("header", 0, marks[0][0], text[: marks[0][0]])] if marks[0][0] else []
    for i, (_, name, body_start) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        sections.append(Section(name, body_start, end, text[body_start:end]))
    return sections


_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}
_DATE = r"(?:(?P<{p}m>[A-Za-z]{{3,9}})\.?\s+|(?P<{p}n>\d{{1,2}})/)?(?P<{p}y>(?:19|20)\d{{2}})"
_RANGE = re.compile(
    _DATE.format(p="a")
    + r"\s*(?:-|\u2013|\u2014|to|until)\s*"
    + r"(?:(?P<present>present|current|now|today|ongoing)|"
    + _DATE.format(p="b")
    + ")",
    re.I,
)
_CLAIMED = re.compile(
    r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)\b(?:\s+of)?\s+(?:\w+\s+){0,3}experience", re.I
)


def _to_month_index(month: str | None, num: str | None, year: str, end: bool) -> int:
    y = int(year)
    if num:
        m = max(1, min(12, int(num)))
    elif month and month[:3].lower() in _MONTHS:
        m = _MONTHS[month[:3].lower()]
    else:
        m = 12 if end else 1
    return y * 12 + (m - 1)


def years_of_experience(
    text: str, as_of: date | None = None, is_relevant: Callable[[str], bool] | None = None
) -> tuple[float, str]:
    """Years of professional experience.

    Computed from date ranges in experience sections (overlaps merged, education ignored).
    With `is_relevant`, only roles whose text passes the predicate count, so ten years as a
    store manager don't satisfy "3+ years of backend engineering".
    Falls back to an explicit "N years of experience" claim only if no dates are found.
    Returns (years, method) where method is 'dates', 'claimed' or 'none'.
    """
    today = as_of or date.today()
    now_idx = today.year * 12 + today.month - 1
    sections = split_sections(text)
    scope = [s.text for s in sections if s.name in ("experience", "body")]
    intervals: list[tuple[int, int]] = []
    any_dates = False
    for chunk in scope:
        matches = list(_RANGE.finditer(chunk))
        for i, m in enumerate(matches):
            any_dates = True
            role_start = chunk.rfind("\n", 0, m.start()) + 1
            role_end = (
                chunk.rfind("\n", 0, matches[i + 1].start()) + 1
                if i + 1 < len(matches)
                else len(chunk)
            )
            if is_relevant and not is_relevant(chunk[role_start:role_end]):
                continue
            start = _to_month_index(m.group("am"), m.group("an"), m.group("ay"), end=False)
            if m.group("present"):
                end = now_idx
            else:
                end = _to_month_index(m.group("bm"), m.group("bn"), m.group("by"), end=True)
            if start <= end <= now_idx + 1:
                intervals.append((start, end + 1))
    if intervals:
        intervals.sort()
        merged = [list(intervals[0])]
        for s, e in intervals[1:]:
            if s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        months = sum(e - s for s, e in merged)
        return round(months / 12, 1), "dates"
    if any_dates:  # dated roles exist but none are relevant: don't fall back to claims
        return 0.0, "dates"
    claims = [float(m.group(1)) for m in _CLAIMED.finditer(text)]
    if claims:
        return max(claims), "claimed"
    return 0.0, "none"
