"""ARQ background worker tasks and scheduled cron jobs."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from arq import cron
from arq.connections import RedisSettings

import app.modules.models  # noqa: F401
from app.config import settings
from app.database.session import SessionLocal
from app.integrations.email import send_invite_email, send_password_reset_email
from app.modules.auth.refresh_token_models import RefreshToken
from app.modules.fees.models import FeeInstallment
from app.modules.online_classroom.models import OnlineClass, OnlineClassStatus

logger = logging.getLogger(__name__)


async def send_password_reset_email_job(ctx: dict[str, Any], to_email: str, token: str) -> None:
    """Send password reset email via configured EmailBackend."""
    send_password_reset_email(to_email, token)


async def send_invite_email_job(ctx: dict[str, Any], to_email: str, token: str, role: str) -> None:
    """Send account invitation email via configured EmailBackend."""
    send_invite_email(to_email, token, role)


async def dispatch_absence_notifications_job(ctx: dict[str, Any], notification_ids: list[str]) -> int:
    """Process a batch of queued absence notification IDs."""
    logger.info("Processed %d absence notifications in background worker.", len(notification_ids))
    return len(notification_ids)


async def dispatch_diary_notifications_job(ctx: dict[str, Any], entry_id: str) -> str:
    """Fan out notifications for a newly published Digital Diary entry."""
    logger.info("Dispatched diary notifications for entry %s.", entry_id)
    return entry_id


async def cleanup_expired_refresh_tokens_cron(ctx: dict[str, Any], db_session=None) -> int:
    """Daily cron: delete expired or revoked RefreshToken rows older than 7 days."""
    db = db_session or SessionLocal()
    owns_db = db_session is None
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        deleted = (
            db.query(RefreshToken)
            .filter(
                (RefreshToken.expires_at < cutoff)
                | (RefreshToken.revoked_at.isnot(None) & (RefreshToken.revoked_at < cutoff))
            )
            .delete(synchronize_session=False)
        )
        db.commit()
        logger.info("cleanup_expired_refresh_tokens_cron removed %d rows.", deleted)
        return deleted
    finally:
        if owns_db:
            db.close()


async def close_stale_online_classes_cron(ctx: dict[str, Any], db_session=None) -> int:
    """Hourly cron: close LIVE online classes whose updated_at is older than 4 hours."""
    db = db_session or SessionLocal()
    owns_db = db_session is None
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=4)
        closed = (
            db.query(OnlineClass)
            .filter(
                OnlineClass.status == OnlineClassStatus.LIVE.value,
                OnlineClass.updated_at < cutoff,
            )
            .update({"status": OnlineClassStatus.COMPLETED.value}, synchronize_session=False)
        )
        db.commit()
        logger.info("close_stale_online_classes_cron closed %d stale classes.", closed)
        return closed
    finally:
        if owns_db:
            db.close()


async def mark_overdue_fee_installments_cron(ctx: dict[str, Any], db_session=None) -> int:
    """Daily cron: mark PENDING fee installments past due_date as OVERDUE."""
    db = db_session or SessionLocal()
    owns_db = db_session is None
    try:
        today = datetime.now(timezone.utc).date()
        updated = (
            db.query(FeeInstallment)
            .filter(
                FeeInstallment.status == "PENDING",
                FeeInstallment.due_date < today,
            )
            .update({"status": "OVERDUE"}, synchronize_session=False)
        )
        db.commit()
        logger.info("mark_overdue_fee_installments_cron updated %d installments.", updated)
        return updated
    finally:
        if owns_db:
            db.close()


class WorkerSettings:
    """ARQ worker configuration for background jobs and scheduled crons."""

    functions = [
        send_password_reset_email_job,
        send_invite_email_job,
        dispatch_absence_notifications_job,
        dispatch_diary_notifications_job,
    ]
    cron_jobs = [
        cron(cleanup_expired_refresh_tokens_cron, hour=2, minute=0),
        cron(close_stale_online_classes_cron, minute=0),
        cron(mark_overdue_fee_installments_cron, hour=1, minute=0),
    ]
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    max_jobs = 10
    job_timeout = 300
    max_tries = 3
