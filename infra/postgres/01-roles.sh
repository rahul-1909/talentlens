#!/bin/sh
# Runs once, when the database volume is first created.
# The API and workers log in as `talentlens_api`: not a superuser, not the table owner, so
# row-level security always applies to them. Migrations run as the owner.
set -eu
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<SQL
CREATE ROLE talentlens_app NOLOGIN;
CREATE ROLE talentlens_api LOGIN PASSWORD '${APP_DB_PASSWORD}' IN ROLE talentlens_app;
GRANT USAGE ON SCHEMA public TO talentlens_app;
SQL
