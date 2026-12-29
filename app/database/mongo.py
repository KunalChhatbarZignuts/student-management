"""MongoDB client helper for audit_logs with offline circuit-breaker fallback."""

from __future__ import annotations

import logging
import time
from typing import Any

from pymongo import DESCENDING, MongoClient

from app.config import settings

logger = logging.getLogger(__name__)

_mongo_client: MongoClient | None = None
_retry_after: float = 0.0
_COOLDOWN_SECONDS = 30.0


_initialized_collections: set[str] = set()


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
        if collection_name not in _initialized_collections and indexes:
            for idx in indexes:
                col.create_index(idx)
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
