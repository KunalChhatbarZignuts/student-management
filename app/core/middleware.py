"""HTTP security headers, CORS, compression, and global rate-limiting middleware."""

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
from app.core.rate_limit import _rate_limit_exceeded_handler, limiter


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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_origin_regex=r"https://.*\.vercel\.app",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000)
