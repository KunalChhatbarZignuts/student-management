"""Redis-backed ARQ job enqueue helper with graceful BackgroundTasks fallback."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import BackgroundTasks

from app.config import settings
from app.core.cache import is_redis_reachable

logger = logging.getLogger(__name__)


def _redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(settings.REDIS_URL)


async def _enqueue_async(job_name: str, *args: Any, **kwargs: Any) -> bool:
    pool = await create_pool(_redis_settings())
    try:
        await pool.enqueue_job(job_name, *args, **kwargs)
        return True
    finally:
        await pool.aclose()


def enqueue_job(
    job_name: str,
    *args: Any,
    background_tasks: BackgroundTasks | None = None,
    fallback_fn: Callable[..., Any] | None = None,
    **kwargs: Any,
) -> str:
    """Enqueue a background job to Redis/ARQ when available, falling back to FastAPI BackgroundTasks.

    Returns 'arq' when queued in Redis or 'fallback' when scheduled in-process.
    """
    if settings.REDIS_ENABLED and is_redis_reachable(settings.REDIS_URL):
        try:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(_enqueue_async(job_name, *args, **kwargs))
            except RuntimeError:
                asyncio.run(_enqueue_async(job_name, *args, **kwargs))
            return "arq"
        except Exception as exc:
            logger.warning("ARQ enqueue failed for %s (%s); falling back to BackgroundTasks.", job_name, exc)

    if background_tasks is not None and fallback_fn is not None:
        background_tasks.add_task(fallback_fn, *args, **kwargs)
    elif fallback_fn is not None:
        fallback_fn(*args, **kwargs)

    return "fallback"
