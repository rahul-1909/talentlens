"""HTTP middleware: request IDs, access logs, security headers, body size limits."""

from __future__ import annotations

import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from talentlens.observability import metrics
from talentlens.observability.logging import request_id_var

log = logging.getLogger("talentlens.http")
_SAFE_ID = re.compile(r"^[\w-]{1,64}$")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-store",  # responses contain candidate data
}
API_CSP = "default-src 'none'; frame-ancestors 'none'"
DOCS_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: "
    "https://fastapi.tiangolo.com; frame-ancestors 'none'"
)


def route_template(request: Request) -> str:
    """Full route template, e.g. /api/v1/candidates/{candidate_id}, for metric labels.

    Built from the matched route's path parameters, so it includes router prefixes and
    never contains an ID. Requests that matched no route share one label.
    """
    if request.scope.get("route") is None:
        return "unmatched"
    params = {str(v): k for k, v in request.path_params.items()}
    return "/".join(
        "{" + params[seg] + "}" if seg in params else seg for seg in request.url.path.split("/")
    )


class RequestContextMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, max_body_bytes: int, hsts: bool):
        super().__init__(app)
        self.max_body_bytes = max_body_bytes
        self.hsts = hsts

    async def dispatch(self, request: Request, call_next) -> Response:
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        # Also on the request scope: the catch-all 500 handler runs outside this middleware,
        # after the context variable has been reset.
        request.state.request_id = rid
        started = time.perf_counter()
        try:
            length = request.headers.get("content-length")
            if length and length.isdigit() and int(length) > self.max_body_bytes:
                response: Response = JSONResponse({"detail": "Request too large"}, status_code=413)
            else:
                response = await call_next(request)
        finally:
            request_id_var.reset(token)
        # Route template ("/api/v1/candidates/{candidate_id}"), never the raw path: raw paths
        # carry IDs and would give every candidate its own time series.
        route = route_template(request)
        elapsed = time.perf_counter() - started
        metrics.HTTP_REQUESTS.labels(request.method, route, str(response.status_code)).inc()
        metrics.HTTP_LATENCY.labels(request.method, route).observe(elapsed)
        response.headers["X-Request-ID"] = rid
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        is_docs = request.url.path in ("/docs", "/redoc")
        response.headers.setdefault("Content-Security-Policy", DOCS_CSP if is_docs else API_CSP)
        if self.hsts:
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        log.info(
            "http_request",
            extra={
                "request_id": rid,
                "method": request.method,
                "path": request.url.path,  # never the query string: it may carry filters/PII
                "status": response.status_code,
                "duration_ms": round(elapsed * 1000, 1),
            },
        )
        return response
