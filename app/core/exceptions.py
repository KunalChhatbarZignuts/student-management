"""Domain exception hierarchy and centralized FastAPI HTTP mapping."""

import logging

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError as SQLAlchemyOperationalError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

logger = logging.getLogger(__name__)


class DomainException(Exception):
    """Base exception raised by domain services and mapped cleanly to HTTP responses."""

    def __init__(
        self,
        detail: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.detail = detail
        self.status_code = status_code
        self.headers = headers
        super().__init__(detail)


class BadRequestError(DomainException):
    def __init__(self, detail: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail=detail, status_code=status.HTTP_400_BAD_REQUEST, headers=headers)


class UnauthorizedError(DomainException):
    def __init__(self, detail: str = "Authentication required", headers: dict[str, str] | None = None) -> None:
        super().__init__(
            detail=detail,
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers=headers or {"WWW-Authenticate": "Bearer"},
        )


class ForbiddenError(DomainException):
    def __init__(self, detail: str = "Operation not permitted") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_403_FORBIDDEN)


class NotFoundError(DomainException):
    def __init__(self, detail: str = "Resource not found") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_404_NOT_FOUND)


class ConflictError(DomainException):
    def __init__(self, detail: str = "Resource conflict") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_409_CONFLICT)


class ValidationError(DomainException):
    def __init__(self, detail: str = "Validation failed") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_422_UNPROCESSABLE_ENTITY)


class BadGatewayError(DomainException):
    def __init__(self, detail: str = "Upstream gateway failure") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_502_BAD_GATEWAY)


class ServiceUnavailableError(DomainException):
    def __init__(self, detail: str = "Service temporarily unavailable") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


class InternalServerError(DomainException):
    def __init__(self, detail: str = "Internal server error") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)


async def domain_exception_handler(_request: Request, exc: DomainException) -> JSONResponse:
    """Translate domain exceptions into standard JSON error responses."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


async def db_busy_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    """Translate DB connection pool saturation or transient DB outages to 503 with Retry-After."""
    logger.error("Database capacity/connectivity error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Database is temporarily busy. Please retry shortly."},
        headers={"Retry-After": "5"},
    )


async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    """Catch-all structured fallback preventing raw stacktrace leaks on unexpected failures."""
    logger.exception("Unhandled server exception: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An internal server error occurred. Please try again shortly."},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach global domain and resilience exception handlers to the FastAPI application."""
    app.add_exception_handler(DomainException, domain_exception_handler)
    app.add_exception_handler(SQLAlchemyTimeoutError, db_busy_exception_handler)
    app.add_exception_handler(SQLAlchemyOperationalError, db_busy_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
