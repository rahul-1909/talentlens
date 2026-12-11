# 0004. Tenant isolation in two layers

Status: accepted · Date: 2026-12-10 · Code: `db/session.py`, `migrations/versions/0001_initial_schema.py`, `tests/test_postgres_rls.py`

## Context
Several organisations share one database. One missing `WHERE org_id = ...` would expose
another company's candidates, which is the worst bug this product can have.

## Decision
1. All application queries go through `TenantScope`, which adds the org filter.
2. Postgres row-level security with `FORCE`, on an app role that doesn't own the tables,
   filters on a per-transaction setting. With no setting, queries return nothing.

The setting is transaction-local and re-applied after each commit by an SQLAlchemy
`after_begin` hook, so it is compatible with PgBouncer in transaction mode.

## Consequences
- An application bug is still stopped by the database, and fails closed.
- Migrations run as the owner role; the app connects as `talentlens_api`. Two roles to
  manage.
- SQLite (used for development and most tests) has no RLS, so the RLS tests run only
  against real Postgres in CI.

## Alternatives considered
- **Database per tenant:** strongest isolation, but heavy to operate for many small
  customers. Worth revisiting for an enterprise tier.
- **Application filtering only:** one forgotten filter away from a breach.
