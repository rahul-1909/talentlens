# syntax=docker/dockerfile:1
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

FROM base AS build
COPY pyproject.toml ./
COPY talentlens ./talentlens
RUN pip install --prefix=/install ".[server,anthropic,openai]"

FROM base AS runtime
# Non-root user: a compromised parser cannot write outside /app or escalate.
RUN useradd --create-home --uid 10001 app
COPY --from=build /install /usr/local
COPY talentlens ./talentlens
COPY alembic.ini ./
COPY migrations ./migrations
USER app
EXPOSE 8000
# One image, several roles: compose, Render or Kubernetes pick the command
# (uvicorn API, celery worker, celery beat, alembic, `python -m talentlens.deploy ...`).
CMD ["talentlens", "--help"]
