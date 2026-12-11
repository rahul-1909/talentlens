"""FastAPI application factory. `uvicorn talentlens.api.main:app`"""

from __future__ import annotations

import hmac
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from talentlens import __version__
from talentlens.api.middleware import RequestContextMiddleware
from talentlens.api.routers import audit, auth, batches, candidates, jobs, users
from talentlens.config import Settings, get_settings
from talentlens.db.session import get_engine
from talentlens.observability import metrics
from talentlens.observability.logging import configure_logging, request_id_var
from talentlens.observability.tracing import setup_tracing
from talentlens.security.ratelimit import RateLimiter

log = logging.getLogger("talentlens.api")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    prod = settings.env == "prod"
    app = FastAPI(
        title="TalentLens API",
        version=__version__,
        docs_url=None if prod else "/docs",  # no public schema browsing in prod
        redoc_url=None,
        openapi_url=None if prod else "/openapi.json",
    )
    app.state.settings = settings
    redis_client = None
    if settings.redis_url:
        import redis

        redis_client = redis.Redis.from_url(
            settings.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5
        )
    app.state.redis = redis_client
    app.state.login_limiter = RateLimiter(
        limit=10, window_s=60, redis=redis_client, prefix="rl:login"
    )
    app.state.upload_limiter = RateLimiter(
        limit=30, window_s=60, redis=redis_client, prefix="rl:upload"
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,  # explicit list, never "*" with credentials
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )
    app.add_middleware(
        RequestContextMiddleware, max_body_bytes=settings.max_upload_bytes, hsts=prod
    )

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Log the details; return only an ID the user can quote to support.
        rid = getattr(request.state, "request_id", None) or request_id_var.get()
        token = request_id_var.set(rid)  # so the error log line carries the same ID
        try:
            log.exception("unhandled_error", extra={"path": request.url.path})
        finally:
            request_id_var.reset(token)
        return JSONResponse({"detail": "Internal error", "request_id": rid}, status_code=500)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz() -> JSONResponse:
        # Ready only when the dependencies a request needs are reachable, so the load
        # balancer stops sending traffic to a replica that would just fail. Component names
        # only: no hosts, versions or error text.
        checks: dict[str, str] = {}
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "down"
        if redis_client is not None:
            try:
                redis_client.ping()
                checks["redis"] = "ok"
            except Exception:
                checks["redis"] = "degraded"  # rate limits fall back to per-replica
        ready = checks["database"] == "ok"
        return JSONResponse(
            {"status": "ready" if ready else "unavailable", "checks": checks},
            status_code=200 if ready else 503,
        )

    @app.get("/metrics", include_in_schema=False)
    def prometheus(request: Request) -> Response:
        # Operational data only (no tenant or candidate data), but still not public.
        if settings.metrics_token is not None:
            expected = f"Bearer {settings.metrics_token.get_secret_value()}"
            given = request.headers.get("authorization", "")
            if not hmac.compare_digest(given.encode(), expected.encode()):
                return Response(status_code=401)
        body, content_type = metrics.render()
        return Response(body, media_type=content_type)

    for r in (auth, users, jobs, batches, candidates, audit):
        app.include_router(r.router, prefix="/api/v1")
    setup_tracing(settings.otel_service_name, settings.otel_endpoint, app=app, engine=get_engine())
    return app


app = create_app()
