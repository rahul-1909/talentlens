"""Job description parser.

Turns any free-text JD into a JobSpec with must-have vs nice-to-have skills and minimum
years. This is only a draft: the recruiter reviews and edits it before scoring, because
a wrong requirement list silently ruins every ranking that follows.
"""

from __future__ import annotations

import re

from talentlens.core.models import JobSpec
from talentlens.core.taxonomy import Taxonomy, default_taxonomy

_MUST = re.compile(
    r"^\W*(requirements?|required( skills| qualifications)?|must[- ]haves?|what you('ll| will)? "
    r"(need|bring)|minimum qualifications|qualifications|you have|who you are|basic qualifications)"
    r"\W*$",
    re.I,
)
_NICE = re.compile(
    r"^\W*(nice[- ]to[- ]haves?|preferred( qualifications| skills)?|bonus( points)?|pluses|"
    r"good to have|desired( skills)?|it'?s a plus( if you have)?|extra credit)\W*$",
    re.I,
)
_OTHER = re.compile(
    r"^\W*(about (us|the (role|team|company))|responsibilities|what you('ll| will) do|benefits|"
    r"perks|the role|role overview|why join us|our stack|tech stack)\W*$",
    re.I,
)
_YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years?|yrs?)", re.I)
_NICE_INLINE = re.compile(r"\b(nice to have|preferred|a plus|bonus|ideally|familiarity)\b", re.I)


def parse_job_description(title: str, text: str, taxonomy: Taxonomy | None = None) -> JobSpec:
    tax = taxonomy or default_taxonomy()
    must: list[str] = []
    nice: list[str] = []
    other: list[str] = []
    bucket = None  # None until a header is seen
    for line in text.splitlines():
        stripped = line.strip()
        if len(stripped) <= 60 and _MUST.match(stripped):
            bucket = "must"
            continue
        if len(stripped) <= 60 and _NICE.match(stripped):
            bucket = "nice"
            continue
        if len(stripped) <= 60 and _OTHER.match(stripped):
            bucket = "other"
            continue
        if bucket == "must":
            # "PostgreSQL; Redis is a plus": judge each clause separately.
            for clause in re.split(r"[;,()]", line):
                found = [h.skill for h in tax.find(clause)]
                (nice if _NICE_INLINE.search(clause) else must).extend(found)
        elif bucket == "nice":
            nice.extend(h.skill for h in tax.find(line))
        else:
            other.extend(h.skill for h in tax.find(line))

    if not must and not nice:  # unstructured JD: everything mentioned is required
        must = other
    else:
        nice.extend(other)

    must_set = list(dict.fromkeys(must))
    nice_set = [s for s in dict.fromkeys(nice) if s not in must_set]
    years = [int(m.group(1)) for m in _YEARS.finditer(text)]
    return JobSpec(
        title=title,
        description=text,
        must_have=must_set,
        nice_to_have=nice_set,
        min_years=float(years[0]) if years else 0.0,  # first mention is the headline ask
    )
