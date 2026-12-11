"""Ranking and agreement metrics used by the eval harness."""

from __future__ import annotations

import math
from collections.abc import Sequence


def precision_at_k(ranked_rel: Sequence[int], k: int, threshold: int = 2) -> float:
    top = ranked_rel[:k]
    return sum(r >= threshold for r in top) / k if k else 0.0


def recall_at_k(ranked_rel: Sequence[int], k: int, threshold: int = 2) -> float:
    total = sum(r >= threshold for r in ranked_rel)
    return sum(r >= threshold for r in ranked_rel[:k]) / total if total else 0.0


def ndcg_at_k(ranked_rel: Sequence[int], k: int) -> float:
    def dcg(rels: Sequence[int]) -> float:
        return sum((2**r - 1) / math.log2(i + 2) for i, r in enumerate(rels[:k]))

    ideal = dcg(sorted(ranked_rel, reverse=True))
    return dcg(ranked_rel) / ideal if ideal else 0.0


def binary_report(predicted: Sequence[bool], actual: Sequence[bool]) -> dict[str, float]:
    tp = sum(p and a for p, a in zip(predicted, actual, strict=True))
    fp = sum(p and not a for p, a in zip(predicted, actual, strict=True))
    fn = sum(a and not p for p, a in zip(predicted, actual, strict=True))
    tn = len(actual) - tp - fp - fn
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    n = len(actual)
    observed = (tp + tn) / n
    expected = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n)
    kappa = (observed - expected) / (1 - expected) if expected < 1 else 1.0
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "kappa": kappa,
        "false_positives": fp,
        "false_negatives": fn,
    }
