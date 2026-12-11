# Architecture

How TalentLens is built today. The original design is in [PLAN.md](PLAN.md); where the
build differs from it, [Planned vs built](#planned-vs-built) says how and why. The reasons
behind the big choices are in the [decision records](adr/).

## System

```mermaid
flowchart LR
    U[Recruiter, hiring manager,<br/>admin, auditor] -->|HTTPS| WEB

    subgraph Public["Only public entry point"]
        WEB["Next.js web app<br/>pages + backend-for-frontend<br/>tokens in httpOnly cookies<br/>CSP nonce per request"]
    end

    subgraph Private["Private network"]
        API["FastAPI (stateless)<br/>auth, roles, validation,<br/>rate limits, audit"]
        W["Celery workers<br/>scoring engine<br/>AI judge gateway"]
        B["Celery beat<br/>nightly retention purge"]
        R[("Redis<br/>queue + shared<br/>rate limits")]
        PG[("Postgres<br/>row-level security,<br/>append-only audit log")]
        S3[("Object store<br/>S3 / MinIO, private")]
    end

    LLM["Claude API<br/>(optional)"]
    OBS["Prometheus, Grafana,<br/>Jaeger (OTLP)"]

    WEB -->|Bearer JWT,<br/>X-Forwarded-For| API
    API --> PG
    API -->|resume bytes| S3
    API -->|batch id + request id| R --> W
    B --> R
    W --> PG
    W --> S3
    W -->|redacted text only| LLM
    API -.->|metrics, traces| OBS
    W -.-> OBS
```

| Component | Code | Runs as | Scales by |
|---|---|---|---|
| Web app + BFF | `frontend/` | Node, standalone build, non-root, read-only FS | Replicas (stateless) |
| API | `backend/talentlens/api/` | Uvicorn | Replicas (stateless; limits in Redis) |
| Scoring engine | `backend/talentlens/core/` | Inside workers (and the CLI) | Workers |
| AI judge gateway | `backend/talentlens/llm/` | Inside workers | Concurrency cap per worker, budget per org |
| Workers | `backend/talentlens/workers/` | Celery, `acks_late`, prefetch 1 | Queue depth |
| Database | `backend/migrations/` | Postgres 16 | Vertical, then read replicas; PgBouncer in front |

## A resume's journey

```mermaid
sequenceDiagram
    autonumber
    actor R as Recruiter
    participant WEB as Web app (BFF)
    participant API
    participant S3 as Object store
    participant Q as Redis queue
    participant W as Worker
    participant DB as Postgres
    participant AI as AI judge

    R->>WEB: Drop 500 resumes (ZIP)
    WEB->>API: Stream upload + JWT from cookie
    API->>API: Role check, job confirmed?, size caps
    API->>S3: Store under server-generated keys
    API->>DB: Batch row + audit "batch.uploaded"
    API->>Q: score_batch(org, batch, request_id)
    API-->>R: 202 Accepted (batch id)
    Q->>W: Deliver task
    W->>S3: Read files
    W->>W: File gate, dedupe, injection scan, redact
    W->>W: Skills, experience, semantic
    opt AI judge on and budget left
        W->>AI: Redacted text + rubric
        AI-->>W: Scores + quotes
        W->>W: Keep only quotes found in the resume
    end
    W->>DB: All candidates + audit "batch.scored", one transaction
    R->>WEB: Open ranking (polls batch status)
    WEB->>API: GET candidates
    API->>DB: SELECT ... (RLS: this org only)
    R->>API: Shortlist, with a note
    API->>DB: Stage event + audit, name revealed
```

Points that matter:

- **The batch is one transaction.** A worker that dies mid-batch leaves nothing behind; the
  task is redelivered (`acks_late`) and starts clean. Duplicate resumes are detected by
  content hash, so redelivery never creates doubles.
- **Retries only for the database being unavailable.** A bad file is recorded as a
  per-file error and the batch carries on; any other failure marks the batch failed with a
  reason instead of retrying forever.
- **The same request ID** travels from the upload request into the task, the logs, the
  trace and the audit row.

## Tenancy and trust boundaries

Every table except `organizations` carries `org_id`. Isolation has two independent layers:

1. **Application:** routes reach the database through `TenantScope`, which adds
   `org_id = :current` to every query and sets it on every insert.
2. **Database:** Postgres row-level security with `FORCE`, on a role that doesn't own the
   tables. The session's tenant is set per transaction (`set_config('app.org_id', ...)`, and
   re-applied after every commit by an `after_begin` hook). With no tenant set, queries
   return nothing.

A bug in layer 1 is caught by layer 2; tests run against real Postgres in CI
(`backend/tests/test_postgres_rls.py`). Another org's IDs return 404, never 403, so they
can't be probed.

| Boundary | What crosses it | Guard |
|---|---|---|
| Browser → web app | Cookies, same-origin requests | httpOnly + Secure + SameSite=Strict cookies, Origin check + custom header on writes, CSP nonce |
| Web app → API | JWT, allow-listed headers | Segment validation, header allow-lists, streaming body caps |
| API → database | Queries | `TenantScope` + RLS; audit table is INSERT-only (grants + trigger) |
| Worker → AI judge | Redacted resume text only | Injection scan first; quotes verified after; budget and circuit breaker |
| Anyone → `/metrics` | Counters | Bearer token, labels without IDs or names |

## Data model

| Table | Holds | Notes |
|---|---|---|
| `organizations` | Name, retention days, monthly AI budget | The tenant |
| `users` | E-mail, Argon2id hash, role, active flag | Role and active flag re-read on every request |
| `refresh_tokens` | SHA-256 of each refresh token | Single-use; replay revokes all of the user's sessions |
| `jobs` | Description, reviewed spec, confirmed flag | Nothing is scored until a person confirms the spec |
| `batches` | Status, counts, per-file errors, AI spend | Spend feeds the monthly budget |
| `candidates` | Redacted text, score, flags, full result JSON, model and prompt versions, `delete_after` | Original file is in the object store; the result JSON is everything the UI explains |
| `stage_events` | From, to, note, who, when | Human decisions only |
| `audit_log` | Action, actor, target, detail, request ID | Append-only, even for the table owner |

## Failure modes

| What fails | What happens | Where |
|---|---|---|
| AI provider down or slow | Circuit breaker opens, fallback model tried, then rules-only scoring flagged "partial score" | `llm/gateway.py` |
| Org's AI budget used up | Batches score rules-only, flagged; audit says `monthly_budget` | `services/screening.py` |
| Worker crashes mid-batch | Task redelivered; batch transaction never committed, so it reruns clean | `workers/tasks.py` |
| Database blip during scoring | Task retried (up to 3 times) | `workers/tasks.py` |
| Corrupt, oversized or zip-bomb file | That file listed with a reason; the rest score | `core/parsing.py` |
| Redis down | Rate limits fall back to per-replica; `/readyz` reports `redis: degraded` but stays ready | `security/ratelimit.py`, `api/main.py` |
| Database down | `/readyz` returns 503, the load balancer stops routing to the replica | `api/main.py` |
| Unexpected exception | 500 with a request ID only; details in the logs | `api/main.py` |

## Scaling

The API and web app are stateless. Scoring cost is the AI judge, which the gateway bounds
with a per-worker concurrency cap, a content-hash cache and the per-org budget. The
measured numbers and their limits are in the README's [Load test](../README.md#load-test)
section. Next steps at higher volume, in order:

1. PgBouncer in transaction mode in front of Postgres (the RLS setting is per transaction,
   so it is compatible).
2. Separate Celery queues for interactive batches and bulk re-scores.
3. Move the AI judge cache from per-worker memory to Redis, so workers share it.
4. Presigned direct-to-S3 uploads, if upload bandwidth through the API becomes the limit
   (see [ADR 0007](adr/0007-uploads-through-the-api.md)).

## Observability

| Signal | Where | Notes |
|---|---|---|
| JSON logs | stdout | Request ID on every line; e-mails and phone numbers scrubbed |
| Metrics | `/metrics` (API), `:9100` (workers) | Traffic, latency, scoring outcomes, human vs system decisions, AI spend, sign-in failures |
| Traces | OTLP to `TL_OTEL_ENDPOINT` | FastAPI, SQLAlchemy, Celery, batch scoring, each AI call; no resume text |
| Audit log | `audit_log` table, `/audit` page | Who did what to which candidate, and why |
| Dashboard | `infra/grafana/dashboards/talentlens.json` | Provisioned by the Compose observability profile |

## Planned vs built

| Planned | Built | Why |
|---|---|---|
| Presigned uploads straight to S3 | Uploads stream through the BFF and API | Files are size-checked and validated before anything is stored, and keys are server-generated. See [ADR 0007](adr/0007-uploads-through-the-api.md) |
| Embeddings in pgvector for the semantic signal | TF-IDF per resume–job pair | Deterministic and testable; the signal is only 15% of the score. pgvector is installed for a later switch |
| Redis cache for AI judge responses | Per-worker in-memory cache | Simpler; Redis is step 3 under Scaling |
| Kanban pipeline board | Stage changes on the candidate page | Not built yet |
| k6 load test | Python asyncio load test | Reuses the eval dataset generator for realistic resumes |
| Kubernetes, SSO, ClamAV, ATS integrations | Not built | Out of scope for this build; the deploy guide covers the path |
