"""Application-wide rate limiter with Redis shared storage and automatic in-memory fallback."""

from fastapi import Request, Response
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.responses import JSONResponse

from app.config import settings
from app.core.cache import is_redis_reachable


def _rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> Response:
    """Return consistent 429 response when rate limit is exceeded."""
    return JSONResponse(
        status_code=429,
        content={"detail": f"Rate limit exceeded: {exc.detail}"},
        headers={"Retry-After": "60"},
    )


def _resolve_storage_uri() -> str:
    if settings.REDIS_ENABLED and is_redis_reachable(settings.REDIS_URL):
        return settings.REDIS_URL
    return "memory://"


_storage_uri = _resolve_storage_uri()

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[settings.RATE_LIMIT_DEFAULT],
    storage_uri=_storage_uri,
    storage_options=(
        {"socket_connect_timeout": 0.5, "socket_timeout": 0.5}
        if _storage_uri.startswith("redis")
        else {}
    ),
    swallow_errors=True,
    in_memory_fallback_enabled=True,
    in_memory_fallback=[settings.RATE_LIMIT_DEFAULT],
    headers_enabled=False,
    enabled=settings.RATE_LIMIT_ENABLED,
)
