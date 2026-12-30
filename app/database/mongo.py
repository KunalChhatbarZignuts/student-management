"""MongoDB client helper for audit/notification logs with TTL indexes and fallback."""

from __future__ import annotations

import logging
import time
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient

from app.config import settings

logger = logging.getLogger(__name__)

_mongo_client: MongoClient | None = None
_retry_after: float = 0.0
_COOLDOWN_SECONDS = 30.0
_SECONDS_PER_DAY = 86_400

_initialized_collections: set[str] = set()


def _get_ttl_policy(collection_name: str) -> tuple[str, int] | None:
    """Return (timestamp_field, retention_days) for collections with automatic expiry."""
    if collection_name in {
        "audit_logs",
        "attendance_audit_history",
        "holiday_audit_history",
        "online_classroom_audit_logs",
    }:
        return ("created_at", settings.AUDIT_LOG_RETENTION_DAYS)
    if collection_name == "absence_notification_logs":
        return ("sent_at", settings.NOTIFICATION_LOG_RETENTION_DAYS)
    return None


def _ensure_ttl_index(col: Any, field: str, retention_days: int) -> None:
    """Create or update a MongoDB TTL index on ``field`` for ``retention_days``."""
    if retention_days <= 0:
        return

    expire_seconds = retention_days * _SECONDS_PER_DAY
    index_name = f"ttl_{field}"
    existing = col.index_information()

    if index_name in existing:
        current_ttl = existing[index_name].get("expireAfterSeconds")
        if current_ttl == expire_seconds:
            return
        col.database.command(
            {
                "collMod": col.name,
                "index": {
                    "name": index_name,
                    "expireAfterSeconds": expire_seconds,
                },
            }
        )
        logger.info(
            "Updated TTL index %s on %s to %d days (%ds).",
            index_name,
            col.name,
            retention_days,
            expire_seconds,
        )
        return

    col.create_index(
        [(field, ASCENDING)],
        name=index_name,
        expireAfterSeconds=expire_seconds,
    )
    logger.info(
        "Created TTL index %s on %s (%d days / %ds).",
        index_name,
        col.name,
        retention_days,
        expire_seconds,
    )


def get_mongo_collection(
    collection_name: str,
    indexes: list[list[tuple[str, int]]] | None = None,
) -> Any | None:
    """Return a MongoDB collection if enabled and reachable, else None."""
    global _mongo_client, _retry_after

    if not settings.MONGODB_ENABLED:
        return None
    if time.monotonic() < _retry_after:
        return None

    try:
        if _mongo_client is None:
            _mongo_client = MongoClient(
                settings.MONGODB_URL,
                serverSelectionTimeoutMS=500,
                connectTimeoutMS=500,
            )
            _mongo_client.admin.command("ping")
        col = _mongo_client[settings.MONGODB_DB][collection_name]
        if collection_name not in _initialized_collections:
            if indexes:
                for idx in indexes:
                    col.create_index(idx)
            ttl_policy = _get_ttl_policy(collection_name)
            if ttl_policy is not None:
                _ensure_ttl_index(col, ttl_policy[0], ttl_policy[1])
            _initialized_collections.add(collection_name)
        return col
    except Exception as exc:
        logger.warning("MongoDB unavailable (%s); falling back for 30s.", exc)
        _mongo_client = None
        _initialized_collections.clear()
        _retry_after = time.monotonic() + _COOLDOWN_SECONDS
        return None


def get_audit_collection() -> Any | None:
    """Return the MongoDB audit_logs collection if enabled and reachable, else None."""
    return get_mongo_collection(
        "audit_logs",
        indexes=[
            [("created_at", DESCENDING)],
            [("action", 1), ("created_at", DESCENDING)],
        ],
    )
