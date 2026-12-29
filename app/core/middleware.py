"""HTTP security headers, observability, CORS, compression, and global rate-limiting middleware."""

import logging
import threading
import time
import uuid
from collections import defaultdict
from typing import Callable, Iterable, Optional

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import _should_exempt, sync_check_limits
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.routing import BaseRoute, Match
from starlette.types import Scope

from app.config import settings
from app.core.logging import request_id_var
from app.core.rate_limit import _rate_limit_exceeded_handler, limiter

obs_logger = logging.getLogger("app.http")


class _MetricsRegistry:
    """Lightweight thread-safe Prometheus text metrics collector."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests_total: dict[tuple[str, str, int], int] = defaultdict(int)
        self.errors_total: int = 0
        self.duration_sum_seconds: float = 0.0
        self.duration_count: int = 0

    def record(self, method: str, path: str, status_code: int, duration_s: float) -> None:
        with self._lock:
            self.requests_total[(method, path, status_code)] += 1
            if status_code >= 500:
                self.errors_total += 1
            self.duration_sum_seconds += duration_s
            self.duration_count += 1

    def render_prometheus(self) -> str:
        with self._lock:
            lines = [
                "# HELP http_requests_total Total HTTP requests processed",
                "# TYPE http_requests_total counter",
            ]
            for (method, path, code), count in sorted(self.requests_total.items()):
                lines.append(
                    f'http_requests_total{{method="{method}",path="{path}",status="{code}"}} {count}'
                )
            lines.extend([
                "# HELP http_server_errors_total Total HTTP 5xx responses",
                "# TYPE http_server_errors_total counter",
                f"http_server_errors_total {self.errors_total}",
                "# HELP http_request_duration_seconds_sum Total HTTP request duration in seconds",
                "# TYPE http_request_duration_seconds_sum counter",
                f"http_request_duration_seconds_sum {self.duration_sum_seconds:.6f}",
                "# HELP http_request_duration_seconds_count Total timed HTTP requests",
                "# TYPE http_request_duration_seconds_count counter",
                f"http_request_duration_seconds_count {self.duration_count}",
            ])
            return "\n".join(lines) + "\n"


metrics_registry = _MetricsRegistry()


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """Assign X-Request-ID, record latency metrics, and log structured request summaries."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_var.set(req_id)
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = req_id
            return response
        finally:
            duration_s = time.perf_counter() - start
            if settings.METRICS_ENABLED and request.url.path != "/metrics":
                metrics_registry.record(request.method, request.url.path, status_code, duration_s)
            obs_logger.info(
                "%s %s -> %s (%.1fms)",
                request.method,
                request.url.path,
                status_code,
                duration_s * 1000,
            )
            request_id_var.reset(token)


def _resolve_route_handler(routes: Iterable[BaseRoute], scope: Scope) -> Optional[Callable]:
    """Resolve FastAPI endpoint callables across top-level routes and nested _IncludedRouters."""
    for route in routes:
        if hasattr(route, "_match"):
            match, _, subroute, _ = route._match(scope)
            if match == Match.FULL and subroute is not None:
                if hasattr(subroute, "endpoint"):
                    return subroute.endpoint
                if hasattr(subroute, "_match"):
                    nested = _resolve_route_handler([subroute], scope)
                    if nested is not None:
                        return nested
        else:
            match, _ = route.matches(scope)
            if match == Match.FULL and hasattr(route, "endpoint"):
                return route.endpoint
    return None


class FastAPIRateLimitMiddleware(BaseHTTPMiddleware):
    """Apply slowapi global rate limits across FastAPI 0.162+ _IncludedRouter trees."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        app = request.app
        active_limiter = app.state.limiter
        if not active_limiter.enabled:
            return await call_next(request)

        handler = _resolve_route_handler(app.routes, request.scope)
        if _should_exempt(active_limiter, handler):
            return await call_next(request)

        error_response, should_inject_headers = sync_check_limits(
            active_limiter, request, handler, app
        )
        if error_response is not None:
            return error_response

        response = await call_next(request)
        if should_inject_headers:
            response = active_limiter._inject_headers(
                response, getattr(request.state, "view_rate_limit", None)
            )
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach OWASP security response headers to every HTTP response."""

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if settings.COOKIE_SECURE:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response


def register_middlewares(app: FastAPI) -> None:
    """Register rate limiter, security headers, CORS, and GZip middleware."""
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # Inner -> Outer ordering: Rate limit runs after CORS so preflight OPTIONS never hits rate limiters
    app.add_middleware(FastAPIRateLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(ObservabilityMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_origin_regex=r"https://.*\.vercel\.app",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000)
