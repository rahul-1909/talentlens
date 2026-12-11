# TalentLens

**Resume screening that shows its work.** Give it a job description and a pile of resumes; it
returns a ranked shortlist where every score is broken down and backed by quotes from the
resume. Names stay hidden until a person shortlists on the merits, manipulation attempts are
caught, and a human makes every decision.

**Live:** [talentlens-screening.vercel.app](https://talentlens-screening.vercel.app) (web app on Vercel; API, worker and database on Render's free plans, so the first visit after a quiet spell takes about a minute: see [deploy guide](docs/DEPLOY.md#2-render--vercel-the-live-demo)).

![Creating a job, uploading 13 resumes, the blind ranking, a candidate's evidence, a flagged manipulation attempt, a human shortlist and the audit log](docs/images/demo.gif)

## In 60 seconds

- **What it is:** a multi-tenant web app and API (Next.js, FastAPI, Postgres, Celery) built
  as the production version of a one-file demo,
  [`ai_recruitment_agent_team`](https://github.com/Shubhamsaboo/awesome-llm-apps/tree/main/advanced_ai_agents/multi_agent_apps/agent_teams/ai_recruitment_agent_team),
  which let an LLM reject candidates and send the e-mail.
- **Scoring:** four signals, not one LLM opinion: skills (did they *use* it, or just list
  it?), experience in relevant roles, semantic match, and an AI judge whose quotes must
  appear in the resume or they're thrown out.
- **Fairness:** identity is removed before any scorer sees the resume. CI swaps names,
  pronouns and schools on every eval resume and fails the build if any score moves more
  than 2 points. Today it moves 0.00.
- **Security:** Postgres row-level security between customers, an append-only audit log,
  tokens the browser's JavaScript never sees, a per-request CSP nonce, shared rate limits,
  per-customer AI budgets, and secret, dependency and image scanning in CI.
- **Proof:** each security control below names the file that implements it, and the
  screenshots and GIF are produced by a Playwright script driving the real app.

| Result | Number |
|---|---|
| Ranking quality (NDCG@10) vs keyword matching | **0.98** vs 0.72 |
| Shortlist precision / recall | **1.00 / 1.00** (keyword matching: 0.67 / 0.22) |
| Score change when only name, pronoun, school change | **0.00** points (CI fails above 2) |
| Prompt-injection resumes flagged / shortlisted | **100% / 0** |
| 500-resume batch, rules-only scoring | **3–6 s** (target: under 10 min) |
| Errors under 32 concurrent users | **0** |
| Tests | 109 backend, 5 browser end-to-end, eval release gates |

Numbers come from a synthetic, labelled dataset and a laptop; [Evaluation](#evaluation) and
[Load test](#load-test) say exactly what that does and doesn't prove.

| | |
|---|---|
| ![The blind ranking: scores, recommendations and flags, no names](docs/images/ranking.png) | ![A candidate's score broken down, each skill marked used in work, only listed, or missing, with the proving line](docs/images/candidate.png) |
| **Blind ranking.** No names or files until someone shortlists. | **Evidence.** Each skill is *used in work*, *only listed* or *missing*, with the proving line. |
| ![A manipulation attempt: hidden instructions found, shown and removed before scoring](docs/images/flagged.png) | ![The audit log: who did what, when, with the system's recommendation next to the human's decision](docs/images/audit.png) |
| **Manipulation caught.** Hidden instructions are removed, shown, and the resume goes to a person. | **Audit log.** Append-only; the human's decision sits next to the system's advice. |

Screenshots show rules-only scoring ("AI judge didn't run"), because they are generated
without an API key. Regenerate them with `TL_SHOWCASE=1 npm run e2e -- showcase` in
`frontend/`, then `python docs/make_demo_gif.py`.

**Docs:** [Architecture](docs/ARCHITECTURE.md) · [Decision records](docs/adr/) ·
[Deploy guide](docs/DEPLOY.md) · [Original plan](docs/PLAN.md)

## What changed from the original

| | Original project | TalentLens |
|---|---|---|
| Resumes per run | 1 | Any number (folder / ZIP, duplicates detected) |
| Roles | 3 hardcoded | Any job description, parsed into must-have / nice-to-have |
| Output | `selected: true/false` | 0-100 score, 4-part breakdown, confidence, explanation, evidence |
| Decision | LLM auto-rejects and emails | Recommendation only; a human decides |
| Bias controls | None | PII blinding + counterfactual fairness tests in CI |
| Prompt injection | Unprotected | Detected, stripped, flagged; LLM can't flip a ranking alone |
| Hallucinations | Unchecked | Every LLM quote verified against the resume, else discarded |
| LLM outage | App fails | Degrades to deterministic score, flagged `partial_score` |
| Secrets | Typed into the UI | Environment / secret manager only |
| Product | Streamlit page, one user | Multi-tenant web app and API: organisations, roles, blind review, audit trail, background workers |
| Tests / eval | None | 109 backend tests, 5 browser end-to-end tests, labelled eval set, release gates in CI |

## How scoring works

```mermaid
flowchart LR
    A[Resume] --> B[File gate<br/>type, size, zip-bomb]
    B --> C[Injection scan<br/>strip + flag]
    C --> D[PII redaction<br/>name, contact, gender,<br/>age, school]
    D --> E1[Skills<br/>taxonomy + aliases,<br/>used vs only listed]
    D --> E2[Semantic<br/>TF-IDF vs JD]
    D --> E3[Experience<br/>relevant dated roles]
    D --> E4[LLM rubric<br/>depth, impact, relevance]
    E4 --> V[Evidence verifier<br/>quotes must exist]
    E1 & E2 & E3 & V --> S[Weighted score<br/>+ flags + confidence]
    S --> R[Recommendation<br/>shortlist / review / not a match]
```

| Signal | Weight | What it measures | Why it is hard to game |
|---|---|---|---|
| Skills | 45% | Coverage of must-have and nice-to-have skills | `k8s` = `EKS` = Kubernetes; a skill only *listed* gets half credit, one *used in a role or project* gets full credit |
| LLM rubric | 25% | Technical depth, impact, role relevance (0-10 each) | Each dimension is scaled by the share of its quotes found verbatim in the resume |
| Semantic | 15% | Overall similarity of resume and JD | Computed on redacted text |
| Experience | 15% | Years in *relevant* dated roles vs the JD minimum | Ten years as a store manager don't count as backend years; overqualification is never penalised (an age proxy) |

Recommendations are `shortlist`, `review` or `not_a_match`. There is no "reject": a resume with a
prompt-injection attempt is always sent to `review` so a person sees it.

## Evaluation

`python eval/run_eval.py` on 39 synthetic resumes across 3 jobs (backend, ML, frontend),
deterministic mode (no LLM):

| Metric | Keyword baseline | TalentLens |
|---|---|---|
| NDCG@10 | 0.72 | **0.98** |
| Shortlist precision | 0.67 | **1.00** |
| Shortlist recall | 0.22 | **1.00** |
| F1 | 0.32 | **1.00** |
| Cohen's kappa vs labels | 0.18 | **1.00** |

| Robustness check | Result |
|---|---|
| Keyword-stuffed resumes flagged | 100% |
| Prompt-injection resumes flagged / shortlisted | 100% / 0 |
| Max score change when only name, pronoun and school change (5 identities x 39 resumes) | **0.00 points** |

**Read these numbers honestly.** The dataset is synthetic (no real people) and each resume is
built from an archetype that targets a known failure mode: synonyms, keyword stuffing, unrelated
careers, injection attacks, juniors, adjacent stacks. Perfect scores mean TalentLens handles
those designed cases, not that it is perfect on real resumes. The baseline is literal keyword
matching with the original project's "70% of required skills" rule. Running with the LLM judge
needs an API key (`TL_LLM_PROVIDER=anthropic`). The next step is a human-labelled set; the harness
already supports it (drop folders into `eval/data/`).

CI runs the eval as a **release gate**: a change that drops NDCG@10 below 0.85, moves any score by
more than 2 points on an identity swap, or lets an injection attempt through blocks the merge.

### Bugs the tests caught while building this

- **A fairness bug.** A school-name regex matched across a line break and swallowed the next
  `Experience` header, so one identity variant ("University of Lagos") lost 15 points while
  others didn't. Fixed by keeping every redaction pattern on one line, with a regression test.
  The counterfactual eval now puts identity cues before the experience section, where this bug
  would show.
- **Silent skill misses.** On Python 3.14 `re.escape` also escapes spaces, so every multi-word
  skill ("REST APIs", "machine learning") never matched. A new test now checks that every alias
  in the taxonomy matches itself.

## Platform

```mermaid
flowchart LR
    U[Recruiter / hiring manager] -->|httpOnly cookies| WEB[Next.js app<br/>session + proxy]
    WEB -->|JWT| API[FastAPI<br/>auth, roles, validation,<br/>rate limits, audit]
    API -->|resume bytes| S3[(Object store<br/>S3 / MinIO, encrypted)]
    API -->|rows, RLS per org| PG[(Postgres<br/>row-level security,<br/>append-only audit log)]
    API -->|batch id| Q[[Redis queue]]
    Q --> W[Celery workers<br/>scoring engine + LLM gateway]
    W --> S3
    W --> PG
    B[Celery beat] -->|nightly| W
```

**The recruiter app** (Next.js, in `frontend/`):

- **Jobs:** paste a job description, then review the requirements read from it. Move a skill
  between must-have and nice-to-have, add one by any alias ("k8s" becomes Kubernetes), and
  confirm. For example, "PyTorch or TensorFlow" is read as both being required; the review step
  is where a person fixes that.
- **Upload:** drag in PDFs, DOCX, TXT or a ZIP. Batch progress updates live, and rejected
  files are listed with the reason.
- **Ranking:** a blind list with score bars and recommendation filters. Keyword stuffing and
  manipulation attempts are flagged in place.
- **Candidate:** the score broken down by signal. Each skill is shown as *used in work*,
  *only listed* or *missing*, with the line that proves it. Also shown: the AI judge's quotes
  and whether each was verified, what was hidden from the scorers, and the redacted resume
  exactly as it was scored.
- **Decision:** shortlist, interview, offer, hire or decline, each with a note; plus the
  stage history. Shortlisting reveals the name and unlocks the original file.
- **Audit log** (admins and auditors) and **Team** (admins): add teammates by role and
  deactivate them.

**How a resume moves through it**

1. A recruiter creates a job. TalentLens reads the job description into a draft list of
   requirements.
2. The recruiter must confirm the list (and can edit it) before anything is scored.
3. Resumes are uploaded (`202 Accepted`) and stored under server-generated keys.
4. A worker validates the files, removes duplicates and scores the rest. All results for a
   batch are written in one transaction, so a crash leaves nothing half-done and the retry
   starts clean.
5. The ranking is **blind**: candidates show as `Candidate 1a2b3c4d`. The original file and
   name unlock only after a person shortlists on the merits.
6. Every pipeline move is a human action with a note. It is recorded next to the system's
   recommendation, so audits can measure how often people overrule it.

| Endpoint | Who |
|---|---|
| `POST /auth/login`, `/auth/refresh`, `/auth/logout`, `GET /auth/me` | anyone |
| `POST /jobs`, `PUT /jobs/{id}/spec`, `POST /jobs/{id}/batches` | admin, recruiter |
| `GET /jobs`, `/jobs/{id}/candidates`, `/candidates/{id}`, `/batches/{id}` | all roles |
| `POST /candidates/{id}/stage`, `GET /candidates/{id}/file` | admin, recruiter, hiring manager |
| `DELETE /candidates/{id}` (right to erasure) | admin |
| `GET /audit` | admin, viewer (auditor) |
| `GET/POST /users`, `POST /users/{id}/deactivate` | admin |

## Security

| Threat | Control | Where |
|---|---|---|
| Malicious upload | Type by magic bytes, size cap, zip-bomb ratio check, no nested archives, one bad file never fails a batch | `core/parsing.py` |
| Prompt injection in resumes | Invisible characters stripped, instruction-like sentences removed before any LLM sees them, flagged for a human, LLM is one of four signals | `core/injection.py` |
| LLM hallucination | Quotes verified verbatim (normalised for case, whitespace, quote styles) | `core/verifier.py` |
| Bias | PII blinding before every scorer; counterfactual tests | `core/redaction.py`, `eval/` |
| PII in logs | JSON logs with IDs only; e-mails and phones scrubbed as a second line of defence | `observability/logging.py` |
| Runaway cost / provider outage | Per-org budget, concurrency cap, circuit breaker, fallback model, response cache | `llm/gateway.py` |
| One customer seeing another's data | Two layers. The app adds `org_id` to every query through one helper (`TenantScope`). Postgres row-level security filters every row on the per-transaction tenant, and fails closed when none is set. Other orgs' IDs return 404, not 403 | `db/session.py`, migration `0001` |
| Stolen passwords | Argon2id; at least 12 characters; login rate-limited per account and per IP; the same error and timing whether or not the e-mail exists | `security/auth.py` |
| Spoofed client IPs | The client IP is read from the end of `X-Forwarded-For` that our own proxy wrote (`TL_TRUSTED_PROXY_HOPS`), so rotating fake addresses at the front doesn't reset the per-IP limit (end-to-end test) | `frontend/lib/session.ts` |
| Brute force spread across replicas | Rate-limit counters in Redis (atomic INCR+EXPIRE), shared by every API replica. If Redis is down, limits fall back to per-replica instead of locking everyone out or letting everything through | `security/ratelimit.py` |
| Stolen tokens | 15-minute JWTs with the algorithm pinned; refresh tokens stored hashed and single-use. Replaying an old refresh token ends every session for that user | `security/auth.py` |
| Fired employee | Role and active status read from the DB on every request, so deactivation applies at once | `api/deps.py` |
| Privilege escalation | Roles map to permissions; routes check permissions. Strict request schemas reject unknown fields such as a smuggled `org_id` | `security/rbac.py`, `api/schemas.py` |
| Tampering with history | Audit rows written in the same transaction as the action. In Postgres, UPDATE/DELETE are revoked and a trigger rejects them, even for the owner | `services/audit.py`, migration `0001` |
| Personal data kept too long | Per-org retention with a nightly purge, plus right-to-erasure. Both delete the file, text, score and history, and leave a tombstone in the audit log | `services/screening.py` |
| Web attacks | Security headers (CSP, nosniff, frame deny, no-store), HSTS in prod, explicit CORS list, body size limit, safe request IDs, downloads forced as attachments | `api/middleware.py` |
| Tokens stolen from the browser | Tokens never reach browser JavaScript. The web app keeps them in httpOnly, Secure, SameSite=Strict cookies and adds them server-side (backend-for-frontend). The refresh cookie is sent only to `/api`; logout revokes it at the API | `frontend/app/api/`, `frontend/lib/session.ts` |
| Cross-site request forgery | SameSite=Strict, plus an Origin check and a custom header on every state-changing call | `frontend/app/api/v1/[...path]/route.ts` |
| Proxy abuse | Path segments validated (no `..` or encoded slashes); only an allow-list of headers forwarded both ways; uploads streamed, never buffered whole | same |
| Open redirect after login | `next=` accepts same-site paths only | `frontend/app/login/page.tsx` |
| Leaky errors | Unhandled errors return only a request ID (the same one in the logs and traces); details go to logs | `api/main.py` |
| Injected scripts (XSS) | A fresh CSP nonce on every page response with `'strict-dynamic'`: only scripts carrying that nonce run, inline event handlers are refused. API routes get `default-src 'none'` | `frontend/proxy.ts` |
| Clickjacking and friends | `frame-ancestors 'none'`, `connect-src 'self'`, no plugins, nosniff, no-referrer, HSTS in prod; no `X-Powered-By` | `frontend/next.config.ts` |
| Metrics leaking | `/metrics` requires a bearer token (prod refuses to start without one). Labels are route templates, never IDs, names or org IDs | `api/main.py`, `api/middleware.py` |
| Insecure deploys | Prod refuses to start with a default JWT secret, SQLite, in-process tasks or an open `/metrics`; API docs off in prod | `config.py` |
| Secrets | Only from environment / secret manager, typed as `SecretStr` | `config.py` |
| Container | Non-root, read-only filesystem, all capabilities dropped, no-new-privileges; image scanned by Trivy in CI | `backend/Dockerfile`, `infra/` |
| Supply chain | `pip-audit`, `npm audit`, security lint rules (`ruff` S), Trivy image scans, gitleaks over the full git history; Dependabot opens weekly update PRs | `.github/` |

### Scaling

- **The API is stateless.** Scale it horizontally behind a load balancer. Rate limits live in
  Redis (`TL_REDIS_URL`), so ten replicas still allow ten login attempts, not a hundred.
  `/readyz` reports the database and Redis, so a replica that can't reach the database
  leaves the load balancer.
- **Scoring runs in workers**, never in a request. Workers acknowledge a task only after it
  finishes, take one task at a time, and scale on queue depth. A crashed worker's batch is
  redelivered, and redelivery is safe.
- **The LLM is the bottleneck and the cost.** The gateway caps concurrency per worker, caches
  by content hash, and stops at a budget. Re-uploading a resume costs nothing.
- **Database.** Connection pool with health checks (PgBouncer in front in prod). The ranking
  is served from an index on `(org_id, job_id, score)`. Large text stays out of list
  responses.
- **Scores don't depend on the batch.** Semantic similarity is computed per resume and job,
  so a candidate scores the same whether uploaded alone or with 500 others.
- **Cost is capped per customer.** Each organisation has a monthly AI-judge budget. When it
  runs out, batches still score with the other three signals, flagged "partial score", and
  the audit log says why.

### Load test

`python loadtest/run.py` starts a throwaway API, uploads one ZIP of 500 synthetic resumes,
then has 32 concurrent clients read rankings and candidate pages for 20 seconds. Last run
(one API process on a laptop, SQLite, scoring in-process, no AI judge;
[`loadtest/reports/loadtest.json`](loadtest/reports/loadtest.json)):

| Measure | Result | Target |
|---|---|---|
| 500-resume batch, upload to fully scored | 3–6 s (6–12 ms per resume) | under 10 min |
| Concurrent reads | 60–170 requests/s, 0 errors | no errors |
| Candidate page p95 | 180–230 ms | |
| Ranking page (50 rows) p95 | 375–765 ms with 32 clients queued on one process; 12 ms alone | |

The wide ranges are run-to-run noise on a shared laptop. With the AI judge on, the judge
dominates: about 2–5 s per resume, bounded by the gateway's concurrency cap, so a 500-resume
batch takes minutes and scales with worker count.

The load test found two real bugs, both fixed with tests:
- The candidate page iterated its history query *after* committing, by which point the
  connection had gone back to the pool, so under concurrency another request could close
  it mid-read (500s at 0.3% of requests). Results are now loaded before the commit.
- The 500 response's request ID was always `null`, because the catch-all handler runs
  outside the middleware that sets it. Now it is the same ID that appears in the logs.

## Observability

- **Metrics** (Prometheus, `/metrics`, bearer token): request rate, latency and errors by
  route template; resumes scored, flags raised, batch time and failures; the system's
  recommendation against the human's decision (how often people overrule it); AI judge
  calls, tokens, spend, latency and budget skips; failed sign-ins. Worker processes are
  merged through Prometheus multiprocess mode.
- **Traces** (OpenTelemetry, off unless `TL_OTEL_ENDPOINT` is set): FastAPI, SQLAlchemy,
  Celery, and spans for batch scoring and each AI judge call. Spans carry IDs and counts,
  never resume text or names (tested).
- **One request ID** links the upload request, the scoring task in the worker, the logs and
  the audit entry, so "why did batch X score this way?" is one search.
- **Dashboard:** `docker compose ... --profile observability up` adds Prometheus, Grafana
  (dashboard provisioned: traffic, latency, scoring, human-vs-system decisions, flags, AI
  spend, sign-in failures) and Jaeger.

## Quickstart

**Engine only (CLI and eval, no services):**

```bash
python -m venv .venv && .venv/bin/pip install -e "backend[dev]"   # Windows: .venv\Scripts\pip
python eval/generate_dataset.py
python eval/run_eval.py
talentlens screen --jd eval/data/backend_engineer/jd.txt \
                  --resumes eval/data/backend_engineer/resumes --explain 3
```

**The API on one machine (SQLite, tasks run in the API process):**

```bash
pip install -e "backend[server,dev]"
cd backend
export TL_TASKS_EAGER=true TL_JWT_SECRET=$(python -c "import secrets;print(secrets.token_urlsafe(48))")
alembic upgrade head
talentlens create-org --name "Demo Co" --admin-email you@example.com   # prompts for a password
uvicorn talentlens.api.main:app --reload    # http://localhost:8000/docs
pytest
```

**The recruiter app** (with the API above running on port 8000):

```bash
cd frontend
npm install
TL_API_URL=http://localhost:8000 npm run dev    # http://localhost:3000
```

**The full stack (web app, API, worker, scheduler, Postgres with RLS, Redis, MinIO):**

```bash
cp .env.example .env   # fill in the passwords and TL_JWT_SECRET
docker compose -f infra/docker-compose.yml --env-file .env up --build
docker compose -f infra/docker-compose.yml exec api talentlens create-org --name "Demo Co" --admin-email you@example.com
# then open http://localhost:3000
# add --profile observability for Prometheus :9090, Grafana :3001, Jaeger :16686
```

**End-to-end tests** (starts its own API with a fresh database and a production build):

```bash
cd frontend && npm run build
npx playwright install chromium        # or PW_CHANNEL=msedge / chrome to use an installed browser
TL_PYTHON=python npm run e2e
```

To add the LLM judge: `pip install -e "backend[anthropic]"`, then sign in with `ant auth login`
(or set `ANTHROPIC_API_KEY`) and set `TL_LLM_PROVIDER=anthropic`. The default model is
`claude-opus-5-5`; `TL_LLM_MODEL` and `TL_LLM_FALLBACK_MODEL` change it.

## Project layout

```
backend/talentlens/
  core/          parsing, injection, redaction, taxonomy, sections, jd, scoring, verifier, pipeline
  llm/           gateway (budget, cache, breaker, fallback), providers, versioned prompts, schemas
  observability/ JSON logging with PII scrubbing, Prometheus metrics, OpenTelemetry tracing
  db/            models, sessions, tenant scoping (TenantScope + RLS hook)
  security/      auth (Argon2id, JWT, refresh rotation), RBAC, rate limiting
  api/           FastAPI app, middleware, schemas, routers
  services/      batch scoring, erasure, retention, audit
  workers/       Celery tasks (score batch, nightly purge)
  storage.py     S3 / MinIO / local object store
  cli.py         `talentlens screen`, `talentlens create-org`
frontend/
  app/api/       login, logout and the token-carrying proxy (server-side only)
  app/(app)/     jobs, ranking, candidate, audit log, team pages
  lib/           API client, session cookies, types
  proxy.ts       per-request CSP nonce
  e2e/           Playwright: sign-in, job, upload, blind ranking, shortlist, roles, audit,
                 spoofed-IP rate limit; showcase.spec.ts captures the screenshots
backend/migrations/  Alembic: schema, RLS policies, append-only audit trigger
backend/tests/   109 tests: security, understanding, gateway, pipeline, API, observability, Postgres RLS
eval/            dataset generator, metrics, harness with release gates
infra/           docker-compose: web, API, worker, beat, Postgres + pgvector, Redis, MinIO;
                 docker-compose.prod.yml + Caddyfile for HTTPS on one host;
                 Prometheus, Grafana dashboard, Jaeger (observability profile)
loadtest/        500-resume batch + concurrent read load, JSON report
original/        untouched original project, kept for comparison
docs/            ARCHITECTURE.md, adr/ (decision records), DEPLOY.md, PLAN.md, images/
```

## Status

| Phase | Status |
|---|---|
| 0. Foundation: config, logging, Docker, CI | Done |
| 1. Core AI engine | Done |
| 2. Evaluation harness | Done (synthetic data; human-labelled set next) |
| 3. Backend: FastAPI, Postgres, auth, RBAC, RLS, Celery, audit log, retention | Done |
| 4. Frontend: Next.js recruiter app | Done |
| 5. Hardening: metrics, tracing, per-org AI budgets, Redis rate limits, CSP nonces, Playwright, load test, secret scanning | Done |
| 6. Ship: README, screenshots and demo GIF, architecture doc, decision records, deploy guide | Done |

**Not yet verified on this build machine** (no Docker): the compose stack, its
observability profile and the production overlay with Caddy, the Postgres row-level-security tests (5 tests, skipped locally, run
in CI against a Postgres service), Celery with a real Redis broker, the gitleaks and Trivy
CI jobs, and the AI judge against the real API. Everything else ran: 104 tests passing,
migrations up / down / up with no drift, the 5 Playwright end-to-end tests (in Edge, against
a production build), the load test, and a browser check that the CSP blocks injected inline
handlers.

**Known gaps:** the Kanban pipeline board from the plan isn't built (stages are changed on
the candidate page). "PyTorch or TensorFlow" in a job description becomes two required
skills; the confirm step lets a recruiter fix it, but the parser should learn "or".
`'strict-dynamic'` stops injected markup and inline handlers but, like any CSP, not code
that already runs in the page.
