# 0009. A labelled eval set gates every release

Status: accepted · Date: 2026-12-10 · Code: `eval/`, `.github/workflows/ci.yml`

## Context
Unit tests show the code runs, not that the ranking is good or fair. Changes to weights,
prompts or the taxonomy can quietly make rankings worse.

## Decision
A labelled dataset covers three jobs and the failure modes that matter: synonyms, keyword
stuffing, unrelated careers, injection attempts, juniors and adjacent stacks. CI runs it
on every change and blocks the merge if NDCG@10 drops below 0.85, an identity swap moves
any score by more than 2 points, or an injection attempt gets shortlisted.

## Consequences
- Quality and fairness are tested the same way as correctness.
- The dataset is synthetic, so its perfect scores show the designed cases are handled,
  not that real-world accuracy is perfect. The harness accepts a human-labelled set as
  extra folders, and that is the most valuable next step.

## Alternatives considered
- **Real resumes:** better signal, but personal data in a repository is not acceptable.
