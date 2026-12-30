import datetime as dt
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import text

from app.config import settings
from app.core.cache import cache_service
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import metrics_registry, register_middlewares
from app.core.rate_limit import limiter
from app.database.session import SessionLocal, engine
from app.modules.online_classroom.ws_manager import ws_manager

configure_logging()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await ws_manager.start_pubsub()
    try:
        yield
    finally:
        await ws_manager.stop_pubsub()
from app.modules import (
    academics,
    ai,
    attendance,
    audit,
    auth,
    diary,
    examinations,
    fees,
    online_classroom,
    parents,
    students,
    teachers,
    timetable,
    users,
)

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Student Management System API",
    version="1.0.0",
    lifespan=lifespan,
)

register_middlewares(app)
register_exception_handlers(app)

if settings.LOGFIRE_ENABLED:
    import logfire

    logfire.configure(
        token=settings.LOGFIRE_TOKEN or None,
        service_name=settings.LOGFIRE_SERVICE_NAME,
        send_to_logfire="if-token-present",
    )
    logfire.instrument_fastapi(app)
    logfire.instrument_sqlalchemy(engine=engine)

# Include Domain Module Routers
app.include_router(auth.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")
app.include_router(students.router, prefix="/api/v1")
app.include_router(parents.router, prefix="/api/v1")
app.include_router(teachers.router, prefix="/api/v1")
app.include_router(academics.router, prefix="/api/v1")
app.include_router(timetable.router, prefix="/api/v1")
app.include_router(attendance.router, prefix="/api/v1")
app.include_router(examinations.router, prefix="/api/v1")
app.include_router(fees.router, prefix="/api/v1")
app.include_router(diary.router, prefix="/api/v1")
app.include_router(online_classroom.router, prefix="/api/v1")
app.include_router(ai.router, prefix="/api/v1")
from app.modules.ai.assistant.router import role_aware_llm_chat
app.add_api_route("/api/v1/ai/assistant/chat", role_aware_llm_chat, methods=["POST"], tags=["AI Assistant"])
app.include_router(audit.router, prefix="/api/v1")


@app.get("/", tags=["Root"])
@limiter.exempt
def root() -> dict:
    return {
        "message": f"{settings.PROJECT_NAME} is running",
        "version": "1.0.0",
        "health": "/health",
        "readiness": "/health/ready",
        "docs": "/docs",
        "redoc": "/redoc",
    }


@app.get("/health", tags=["Health"])
@limiter.exempt
def health_check() -> dict:
    """Liveness probe: verifies the application process is running."""
    return {
        "status": "ok",
        "service": settings.PROJECT_NAME,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
    }


@app.get("/metrics", tags=["Observability"], response_class=PlainTextResponse)
@limiter.exempt
def prometheus_metrics() -> str:
    """Expose Prometheus-compatible request and error metrics."""
    return metrics_registry.render_prometheus()


@app.get("/health/ready", tags=["Health"])
@app.get("/ready", tags=["Health"])
@limiter.exempt
def readiness_check(response: Response) -> dict:
    """Readiness probe: verifies database and cache status before routing traffic."""
    redis_status = cache_service.status()
    try:
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
        return {
            "status": "ready",
            "database": "connected",
            "redis": redis_status,
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
    except Exception as exc:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "unhealthy",
            "database": "disconnected",
            "redis": redis_status,
            "error": str(exc),
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
