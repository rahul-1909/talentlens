# 0003. Blind review until shortlist

Status: accepted · Date: 2026-12-10 · Code: `core/redaction.py`, `eval/`, `api/routers/candidates.py`

## Context
Names, photos, schools and addresses signal gender, ethnicity, age and class. Both the AI
judge and human reviewers are influenced by them.

## Decision
Identity is redacted before any scorer sees the text (name, contact details, links, school,
gendered pronouns, age cues). The ranking shows `Candidate 1a2b3c4d`; the original file and
name unlock only after a person shortlists. CI swaps names, pronouns and schools across
every eval resume and fails the build if any score moves more than 2 points.

## Consequences
- The first pass is judged on skills and experience. The counterfactual test currently
  measures 0.00 points of change.
- Redaction is pattern-based and can miss cues (for example a club membership). The
  counterfactual test is the safety net, and it already caught one real bug: a school
  regex that swallowed the next section for one identity only.
- Hiring managers who want to see a name must make a decision first, which is the point.

## Alternatives considered
- **Hide names in the UI only:** the scorers would still see them.
