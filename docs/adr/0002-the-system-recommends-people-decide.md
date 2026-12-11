# 0002. The system recommends; people decide

Status: accepted · Date: 2026-12-10 · Code: `api/routers/candidates.py`, `core/scoring.py`

## Context
Automated rejection of job applicants is the highest-risk use of AI in hiring. It is
restricted or regulated in several places (for example the EU AI Act treats recruitment
as high-risk, and New York City requires bias audits of automated employment decision
tools), and an error silently removes a person from consideration.

## Decision
Recommendations are `shortlist`, `review` or `not_a_match`. There is no reject action for
the system. Every stage change is a human action with an optional note, stored next to the
system's recommendation. Resumes with a manipulation attempt always go to `review`.

## Consequences
- A person looks at every outcome that matters, and the audit log shows how often people
  overrule the system (also a metric: `tl_human_decisions_total`).
- Recruiters do slightly more clicking than with full automation.

## Alternatives considered
- **Auto-reject below a threshold:** faster, but turns a ranking error into a lost
  candidate with nobody noticing.
