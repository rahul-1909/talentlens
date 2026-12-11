# 0001. Score with four signals, not one LLM verdict

Status: accepted · Date: 2026-12-10 · Code: `core/scoring.py`, `core/pipeline.py`, `core/verifier.py`

## Context
The original project asked one LLM "is this candidate a fit?" and acted on the yes/no. That
answer can't be explained, changes between runs, costs money per resume, stops when the
provider does, and can be steered by text hidden in the resume.

## Decision
The score is a weighted sum of four signals: skills (45%), the AI judge's rubric (25%),
semantic similarity (15%) and relevant experience (15%). The three non-LLM signals are
deterministic. The AI judge's dimensions are scaled by the share of its quotes found
verbatim in the resume; unverified quotes are discarded.

## Consequences
- Every score breaks down into parts a recruiter can check, and the same resume gets the
  same rules-based score every time.
- With no API key, no budget or a provider outage, scoring still works on 75% of the
  weight, flagged "partial score".
- A prompt injection can move at most the 25% the judge controls, and the injection scanner
  removes it first.
- The weights are a judgement call. They are kept in one place and the eval harness
  measures any change to them.

## Alternatives considered
- **LLM only:** best at nuance, worst at everything above.
- **Keywords only:** cheap and explainable, but rewards keyword stuffing; it scores 0.72
  NDCG@10 against 0.98 on the eval set.
