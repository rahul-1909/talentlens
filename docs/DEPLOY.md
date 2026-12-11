# Deploy guide

Two ways to run TalentLens for real users: one Linux host with Docker Compose (a pilot or a
small team), and managed cloud services (the path to scale). Both use the same images.

> **Status:** the Compose files and this guide are written against the code, but the
> Compose stack hasn't been run end to end yet (the build machine had no Docker). Expect to
> fix small things on the first run, and run the checklist at the end before real resumes
> go in.

## 1. One host with Docker Compose

**You need:** a Linux VM (2 vCPU and 4 GB RAM is enough for a pilot), Docker with Compose
v2.24 or newer, a domain name pointing at the VM, and ports 80 and 443 open. Nothing else
should be reachable from outside.

### Configure

```bash
git clone <your fork> talentlens && cd talentlens
cp .env.example .env
chmod 600 .env
```

Fill in `.env`. Generate every secret; never reuse one:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

| Variable | Value |
|---|---|
| `TL_ENV` | `prod` (refuses to start with unsafe settings) |
| `TL_DOMAIN` | e.g. `talentlens.example.com` |
| `TL_JWT_SECRET` | generated, 32+ characters |
| `TL_METRICS_TOKEN` | generated |
| `TL_CORS_ORIGINS` | `["https://talentlens.example.com"]` |
| `POSTGRES_PASSWORD`, `APP_DB_PASSWORD` | generated, different from each other |
| `REDIS_PASSWORD` | generated |
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` | user name and a generated password |
| `TL_LLM_PROVIDER` | `none` (rules-only), or `anthropic` to turn the AI judge on |
| `ANTHROPIC_API_KEY` | only with `anthropic` |
| `TL_LLM_BUDGET_USD` | AI spend cap for one batch run |

Organisations get a monthly AI budget (`llm_monthly_budget_usd`, default $100) and a
retention period (`retention_days`, default 180) on their row in `organizations`.

### Start

```bash
docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml \
  --env-file .env up -d --build
```

The prod overlay ([`infra/docker-compose.prod.yml`](../infra/docker-compose.prod.yml)) puts
Caddy in front for HTTPS (certificates are automatic), removes every other published port,
tells the web app to trust exactly one proxy hop for client IPs, and restarts services
after a reboot. Migrations run once, as the database owner, before the API starts.

Create the first organisation and admin (the password is prompted for, never echoed):

```bash
docker compose -f infra/docker-compose.yml exec api \
  talentlens create-org --name "Acme" --admin-email admin@acme.example --retention-days 180
```

Sign in at `https://<TL_DOMAIN>` and add teammates on the **Team** page.

### Observability (optional)

Add `--profile observability` to run Prometheus, Grafana and Jaeger, and set
`GRAFANA_ADMIN_PASSWORD` and `TL_OTEL_ENDPOINT=http://jaeger:4318` in `.env`. Their ports
are bound to localhost; reach them through an SSH tunnel:

```bash
ssh -L 3001:localhost:3001 -L 16686:localhost:16686 you@your-host
# Grafana: http://localhost:3001 (dashboard "TalentLens"), Jaeger: http://localhost:16686
```

Alerts worth setting first: 5xx rate above 1% for 5 minutes, `tl_batch_failures_total`
increasing, `tl_llm_calls_total{outcome="circuit_open"}` increasing, `/readyz` failing, and
disk above 80%.

### Back up and restore

Resumes are personal data: backups must be encrypted and follow the same retention period.

| What | How | Restore |
|---|---|---|
| Database | `docker compose ... exec postgres pg_dump -U talentlens -Fc talentlens > db-$(date +%F).dump`, nightly, encrypted, off the host | `pg_restore -U talentlens -d talentlens --clean db-....dump` |
| Resume files | `mc mirror` the `talentlens-resumes` bucket to an encrypted bucket elsewhere | `mc mirror` back |
| `.env` | In your password manager or secret store | Copy back, `chmod 600` |

Test a restore before you need one. A candidate erased after a backup reappears if that
backup is restored, so re-run erasures from the audit log (`candidate.erased` entries)
after any restore.

### Upgrade

```bash
git pull
docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml \
  --env-file .env up -d --build
```

The `migrate` service applies new migrations before the API starts. Take a database backup
first; every migration has a downgrade, but restoring a backup is the safer rollback.

## 2. Render + Vercel (the live demo)

The live demo runs this way, on free plans only: the web app on Vercel, Postgres on
[Neon](https://neon.tech), the API, worker and Key Value on Render from
[`render.yaml`](../render.yaml). Free plans are for a demo, not for customers:

- The API sleeps after 15 idle minutes; the first visit after that takes about a minute.
- Render has no free background workers, so the worker runs inside the API service
  (`python -m talentlens.deploy all`).
- Free Key Value doesn't persist, so work queued during a restart is lost.
- Neon's free database is small (0.5 GB) and pauses when idle (about a second to wake).
  Render's own free Postgres would be deleted 30 days after creation, which is why the
  database is on Neon.

For always-on (about $14/month on Render, plus Neon's paid plan if you outgrow the free
one): set the API plan to `0.5c-512mb`, run it with `deploy api`, and add a `worker`
service (`0.5c-512mb`) running `deploy worker`.

How it differs from Compose, and why:

| Concern | Render setup |
|---|---|
| One database user (the owner) | `talentlens.deploy` migrates as the owner, creates the non-owner `talentlens_api` login, and runs the app as it, so row-level security still applies |
| No shared disk between API and worker | `TL_STORAGE_BACKEND=db`: resume files are rows in Postgres, under the same row-level security |
| The API has a public URL | The API ignores client-supplied `X-Forwarded-For`; it takes the address Render's proxy appended (`TL_TRUSTED_PROXY_HOPS=1`), or the user's IP from the web app when signed with `TL_PROXY_SECRET` |
| No separate scheduler | The worker runs the nightly retention purge itself (`celery worker -B`) |
| No Shell on the free plan | The first organisation and admin come from `TL_BOOTSTRAP_*`, created once on first start |
| Vercel caps request bodies at 4.5 MB | The upload screen sends large selections as several uploads |

Steps:

1. **Vercel** (web app): `cd frontend && vercel link`, then set two production
   environment variables: `TL_TRUSTED_PROXY_HOPS=1`
   and `TL_PROXY_SECRET` (a random value, e.g. `python -c "import secrets;
   print(secrets.token_urlsafe(48))"`). Don't deploy yet: the API's address comes next.
2. **Neon:** create a project (Postgres 16 or later) and copy its **direct** connection
   string, not the pooled one: the app sets the tenant per transaction and creates a role,
   which a connection pooler can get in the way of.
3. **Render:** Dashboard → New → Blueprint → pick the repository. Render asks for:
   - `TL_OWNER_DATABASE_URL`: the Neon connection string.
   - `TL_PROXY_SECRET`: the same value as on Vercel.
   - `TL_BOOTSTRAP_ORG_NAME`, `TL_BOOTSTRAP_ADMIN_EMAIL`, `TL_BOOTSTRAP_PASSWORD`: your
     organisation and the admin you'll sign in as. Created on the first start only.
4. Copy the API's address from its Render page. Render adds a suffix when the name is
   taken (the demo's is `talentlens-api-nzc6.onrender.com`), and the bare
   `talentlens-api.onrender.com` belongs to someone else, so never guess it: the web app
   sends sign-ins to this address. Check `<address>/readyz` returns `ready`, set it as
   `TL_API_URL` on Vercel, and run `vercel deploy --prod`.
5. Sign in on the web app. You can delete `TL_BOOTSTRAP_PASSWORD` from Render afterwards.

The database owner must be allowed to create roles (`CREATE ROLE`): true for Neon's and
Render's owner roles, verified on the demo.

## 3. Managed cloud

The same containers, with the stateful parts handed to managed services:

| Piece | AWS example | Notes |
|---|---|---|
| Web, API, workers, beat | ECS Fargate or EKS | Web is the only service with a public load balancer. One beat replica only |
| Postgres | RDS for PostgreSQL 16, Multi-AZ | Run migrations as the owner; the app connects as `talentlens_api` so row-level security applies. Create both roles as in [`infra/postgres/01-roles.sh`](../infra/postgres/01-roles.sh) |
| Connection pooling | RDS Proxy or PgBouncer, transaction mode | Compatible: the tenant setting is per transaction |
| Redis | ElastiCache, TLS and auth on | Broker (`TL_BROKER_URL`) and shared rate limits (`TL_REDIS_URL`) |
| Files | S3, private, SSE-KMS, versioning, lifecycle rule matching retention | Leave `TL_S3_ENDPOINT_URL` empty; use a task role, not access keys |
| Secrets | Secrets Manager → environment variables | Never in images or task definitions in plain text |
| TLS and WAF | ALB + ACM certificate, AWS WAF | Set `TL_TRUSTED_PROXY_HOPS` to the number of proxies that append to `X-Forwarded-For` (ALB alone: 1; CloudFront + ALB: 2) |
| Metrics, traces | Managed Prometheus + Grafana, an OTLP collector | Scrape `/metrics` with the bearer token |

Scale the API and web on CPU, and workers on queue length. Each worker process makes at
most `TL_LLM_MAX_CONCURRENCY` AI calls at once, so (worker processes × that number) must
stay under your provider's rate limit.

## Before real resumes go in

- [ ] `TL_ENV=prod`, and the API started (it refuses unsafe settings).
- [ ] Only ports 80 and 443 reachable from the internet (`nmap` from outside).
- [ ] `https://` works and `http://` redirects.
- [ ] The API isn't reachable from outside; from inside, `/docs` is gone and `/metrics`
      returns 401 without the token:
      `docker compose -f infra/docker-compose.yml exec api python -c "import urllib.request as u; u.urlopen('http://localhost:8000/metrics')"`
      should fail with `HTTP Error 401`.
- [ ] Sign-in rate limit: 11 wrong passwords in a minute gets "Too many attempts".
- [ ] A user in one organisation gets 404 for another organisation's candidate URL.
- [ ] Backups run, are encrypted, and a restore has been tested.
- [ ] Retention period agreed with the customer and set on their organisation.
- [ ] If the AI judge is on: a data processing agreement with the provider covers resume
      text (identity is redacted first, but the rest of the resume is still personal data),
      and the monthly budget is set.
- [ ] Someone owns the alerts above.
