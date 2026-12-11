"""Skill taxonomy: maps the many ways people write a skill to one canonical name.

"k8s", "EKS" and "Kubernetes" all count as Kubernetes. Plain keyword matching (what the
original project's LLM prompt effectively did) misses these and wrongly rejects people.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

_LEFT = r"(?<![\w+#.\-/])"
_RIGHT = r"(?![\w+#\-/]|\.\w)"


@dataclass(frozen=True)
class SkillHit:
    skill: str
    start: int
    end: int


class Taxonomy:
    def __init__(self, mapping: dict[str, list[str]]):
        self.canonical = sorted(mapping)
        self._lookup = {c.lower(): c for c in self.canonical}
        alternatives_ci: list[tuple[str, str]] = []
        alternatives_cs: list[tuple[str, str]] = []
        for canon, aliases in mapping.items():
            for alias in {canon, *aliases}:
                if alias.startswith("="):
                    alternatives_cs.append((alias[1:], canon))
                elif alias != canon or not any(a.startswith("=") for a in aliases):
                    alternatives_ci.append((alias.lower(), canon))
        self._alias_ci = dict(alternatives_ci)
        self._alias_cs = dict(alternatives_cs)
        self._re_ci = self._compile(self._alias_ci, re.I)
        self._re_cs = self._compile(self._alias_cs, 0) if self._alias_cs else None

    @staticmethod
    def _compile(aliases: dict[str, str], flags: int) -> re.Pattern[str]:
        # Longest first so "react native" wins over "react", "spring boot" over "spring".
        alts = sorted(aliases, key=len, reverse=True)
        # Escape word by word: re.escape may escape spaces, so a later str.replace on " "
        # would silently corrupt every multi-word alias. Separators never cross lines.
        body = "|".join(r"[ \t\-]+".join(map(re.escape, a.split(" "))) for a in alts)
        return re.compile(f"{_LEFT}(?:{body}){_RIGHT}", flags)

    def resolve(self, name: str) -> str | None:
        """Map a free-text skill name (e.g. from a JD form) to its canonical name."""
        key = name.strip().lower()
        return self._lookup.get(key) or self._alias_ci.get(key) or self._alias_cs.get(name.strip())

    def find(self, text: str) -> list[SkillHit]:
        hits: list[SkillHit] = []
        for m in self._re_ci.finditer(text):
            alias = re.sub(r"[ \t\-]+", " ", m.group(0).lower())
            canon = self._alias_ci.get(alias) or self._alias_ci.get(m.group(0).lower())
            if canon:
                hits.append(SkillHit(canon, m.start(), m.end()))
        if self._re_cs:
            for m in self._re_cs.finditer(text):
                hits.append(SkillHit(self._alias_cs[m.group(0)], m.start(), m.end()))
        return sorted(hits, key=lambda h: h.start)

    def skills_in(self, text: str) -> set[str]:
        return {h.skill for h in self.find(text)}


@lru_cache
def default_taxonomy() -> Taxonomy:
    raw = resources.files("talentlens.core").joinpath("data/skills.json").read_text("utf-8")
    data = {k: v for k, v in json.loads(raw).items() if not k.startswith("_")}
    return Taxonomy(data)
