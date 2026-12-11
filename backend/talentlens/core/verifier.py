"""Evidence verifier: an LLM quote only counts if it really appears in the resume.

This is the main guard against hallucinated claims ("5 years of Kubernetes") making it
into a score. Matching is exact after light normalisation (case, whitespace, quote and
dash styles); quotes using "..." must have every fragment present, in order.
"""

from __future__ import annotations

import re

_TRANSLATE = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2022": " ",
        "\u00a0": " ",
    }
)
MIN_QUOTE_CHARS = 8


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_TRANSLATE).lower()).strip(" .,;:\"'")


def quote_in_text(quote: str, text: str) -> bool:
    norm_text = _norm(text)
    fragments = [_norm(f) for f in re.split(r"\.\.\.|\u2026", quote)]
    fragments = [f for f in fragments if f]
    if not fragments or sum(len(f) for f in fragments) < MIN_QUOTE_CHARS:
        return False
    pos = 0
    for frag in fragments:
        idx = norm_text.find(frag, pos)
        if idx < 0:
            return False
        pos = idx + len(frag)
    return True
