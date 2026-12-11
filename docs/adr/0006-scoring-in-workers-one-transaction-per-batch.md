# 0006. Scoring in workers, one transaction per batch

Status: accepted · Date: 2026-12-10 · Code: `workers/tasks.py`, `services/screening.py`

## Context
A 500-resume batch with the AI judge takes minutes. Doing it inside an HTTP request ties
up the API and fails on any timeout; doing it resume by resume leaves half-scored batches
when a worker dies.

## Decision
Upload returns `202 Accepted`; a Celery task scores the batch. Tasks are acknowledged only
after they finish (`acks_late`, `reject_on_worker_lost`, prefetch 1). All of a batch's
results are written in one transaction, duplicates are detected by content hash, and only
database-unavailable errors are retried.

## Consequences
- A crash means redelivery and a clean rerun, never a partial or doubled batch.
- Results appear all at once rather than streaming in. Acceptable at current batch sizes;
  chunked commits with per-chunk idempotency keys are the path if batches grow large.
- In development, `TL_TASKS_EAGER=true` runs tasks in-process so no broker is needed.

## Alternatives considered
- **FastAPI background tasks:** lost on restart, no retries, no separate scaling.
