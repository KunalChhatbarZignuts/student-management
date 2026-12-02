"""Production Redis cache service with circuit breaker and atomic namespace versioning."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar
from urllib.parse import urlparse

import redis
from pydantic import BaseModel

from app.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T")


def is_redis_reachable(url: str, timeout: float = 0.2) -> bool:
    """Quickly probe Redis TCP/ping connectivity so offline environments never stall."""
    if not url:
        return False
    try:
        client = redis.from_url(
            url,
            socket_connect_timeout=timeout,
            socket_timeout=timeout,
        )
        return bool(client.ping())
    except Exception:
        return False


class CacheService:
    """Thread-safe Redis cache wrapper with circuit-breaker degradation and O(1) namespace epochs."""

    _CIRCUIT_COOLDOWN_SECONDS = 30.0
    _EPHEMERAL_MAX_ITEMS = 2048

    def __init__(
        self,
        *,
        redis_url: str | None = None,
        enabled: bool | None = None,
        default_ttl: int | None = None,
    ) -> None:
        self._redis_url = redis_url if redis_url is not None else settings.REDIS_URL
        self._enabled = enabled if enabled is not None else settings.REDIS_ENABLED
        self._default_ttl = default_ttl if default_ttl is not None else settings.CACHE_DEFAULT_TTL_SECONDS
        self._lock = threading.Lock()
        self._client: redis.Redis | None = None
        self._retry_after: float = 0.0
        self._local_epochs: dict[str, int] = {}
        self._ephemeral_fallback: dict[str, tuple[float | None, Any]] = {}

    def _get_client(self) -> redis.Redis | None:
        if not self._enabled or not self._redis_url:
            return None
        now = time.monotonic()
        if now < self._retry_after:
            return None
        if self._client is not None:
            return self._client

        with self._lock:
            if time.monotonic() < self._retry_after:
                return None
            if self._client is not None:
                return self._client
            try:
                client = redis.from_url(
                    self._redis_url,
                    decode_responses=True,
                    socket_connect_timeout=0.5,
                    socket_timeout=0.5,
                    health_check_interval=30,
                )
                client.ping()
                self._client = client
                parsed = urlparse(self._redis_url)
                logger.info("Redis cache connected (%s:%s)", parsed.hostname, parsed.port)
                return self._client
            except Exception as exc:
                self._trip_circuit(exc)
                return None

    def _trip_circuit(self, exc: Exception) -> None:
        was_active = self._retry_after > time.monotonic()
        self._client = None
        self._retry_after = time.monotonic() + self._CIRCUIT_COOLDOWN_SECONDS
        if not was_active:
            logger.warning("Redis unavailable (%s); using direct DB / local fallback for %ss", exc, int(self._CIRCUIT_COOLDOWN_SECONDS))

    def _epoch_key(self, namespace: str) -> str:
        return f"cache:ns:{namespace}:epoch"

    def get_namespace_epoch(self, namespace: str) -> int:
        client = self._get_client()
        if client is not None:
            try:
                raw = client.get(self._epoch_key(namespace))
                if raw is None:
                    client.setnx(self._epoch_key(namespace), "1")
                    return 1
                return int(raw)
            except Exception as exc:
                self._trip_circuit(exc)
        with self._lock:
            return self._local_epochs.setdefault(namespace, 1)

    def invalidate_namespace(self, namespace: str) -> int:
        """Atomically bump namespace epoch in O(1), invalidating all cached keys for the module."""
        client = self._get_client()
        if client is not None:
            try:
                new_val = int(client.incr(self._epoch_key(namespace)))
                with self._lock:
                    self._local_epochs[namespace] = new_val
                return new_val
            except Exception as exc:
                self._trip_circuit(exc)
        with self._lock:
            new_val = self._local_epochs.get(namespace, 1) + 1
            self._local_epochs[namespace] = new_val
            return new_val

    def invalidate_namespaces(self, *namespaces: str) -> None:
        for ns in namespaces:
            self.invalidate_namespace(ns)

    @staticmethod
    def build_key(**params: Any) -> str:
        """Build a stable, fixed-length key suffix from arbitrary query/filter parameters."""
        canonical = json.dumps(params, sort_keys=True, default=str, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]

    def _full_key(self, namespace: str, key: str) -> str:
        epoch = self.get_namespace_epoch(namespace)
        return f"cache:{namespace}:v{epoch}:{key}"

    def get_json(self, namespace: str, key: str) -> Any | None:
        client = self._get_client()
        if client is None:
            return None
        try:
            raw = client.get(self._full_key(namespace, key))
            return json.loads(raw) if raw is not None else None
        except Exception as exc:
            self._trip_circuit(exc)
            return None

    def set_json(self, namespace: str, key: str, value: Any, ttl: int | None = None) -> bool:
        client = self._get_client()
        if client is None:
            return False
        effective_ttl = ttl if ttl is not None else self._default_ttl
        try:
            serialized = json.dumps(value, default=str)
            client.setex(self._full_key(namespace, key), max(1, effective_ttl), serialized)
            return True
        except Exception as exc:
            self._trip_circuit(exc)
            return False

    def get_or_set_model(
        self,
        namespace: str,
        key: str,
        loader: Callable[[], T],
        *,
        model_type: type[BaseModel],
        ttl: int | None = None,
    ) -> T:
        """Read-through cache helper for a single Pydantic response model."""
        cached = self.get_json(namespace, key)
        if cached is not None:
            return model_type.model_validate(cached)  # type: ignore[return-value]

        result = loader()
        payload = result.model_dump(mode="json") if isinstance(result, BaseModel) else result
        self.set_json(namespace, key, payload, ttl=ttl)
        return result

    def get_or_set_model_list(
        self,
        namespace: str,
        key: str,
        loader: Callable[[], list[T]],
        *,
        item_type: type[BaseModel],
        ttl: int | None = None,
    ) -> list[T]:
        """Read-through cache helper for lists of Pydantic models."""
        cached = self.get_json(namespace, key)
        if cached is not None and isinstance(cached, list):
            return [item_type.model_validate(item) for item in cached]  # type: ignore[misc]

        result = loader()
        payload = [
            item.model_dump(mode="json") if isinstance(item, BaseModel) else item
            for item in result
        ]
        self.set_json(namespace, key, payload, ttl=ttl)
        return result

    def get_or_set_raw(
        self,
        namespace: str,
        key: str,
        loader: Callable[[], T],
        *,
        ttl: int | None = None,
    ) -> T:
        """Read-through cache helper for JSON-serializable dicts/lists/primitives."""
        cached = self.get_json(namespace, key)
        if cached is not None:
            return cached
        result = loader()
        self.set_json(namespace, key, result, ttl=ttl)
        return result

    def get_ephemeral(self, key: str) -> Any | None:
        """Fetch short-lived state from Redis, falling back safely to process-local dict."""
        client = self._get_client()
        if client is not None:
            try:
                raw = client.get(f"ephemeral:{key}")
                return json.loads(raw) if raw is not None else None
            except Exception as exc:
                self._trip_circuit(exc)

        with self._lock:
            entry = self._ephemeral_fallback.get(key)
            if not entry:
                return None
            exp, val = entry
            if exp is not None and time.monotonic() > exp:
                self._ephemeral_fallback.pop(key, None)
                return None
            return val

    def set_ephemeral(self, key: str, value: Any, ttl_seconds: int = 7200) -> None:
        """Store short-lived state in Redis with TTL, plus process-local fallback."""
        client = self._get_client()
        if client is not None:
            try:
                client.setex(f"ephemeral:{key}", max(1, ttl_seconds), json.dumps(value, default=str))
                return
            except Exception as exc:
                self._trip_circuit(exc)

        with self._lock:
            if len(self._ephemeral_fallback) >= self._EPHEMERAL_MAX_ITEMS:
                oldest_key = next(iter(self._ephemeral_fallback))
                self._ephemeral_fallback.pop(oldest_key, None)
            self._ephemeral_fallback[key] = (time.monotonic() + ttl_seconds, value)

    def delete_ephemeral(self, key: str) -> None:
        client = self._get_client()
        if client is not None:
            try:
                client.delete(f"ephemeral:{key}")
            except Exception as exc:
                self._trip_circuit(exc)
        with self._lock:
            self._ephemeral_fallback.pop(key, None)

    def status(self) -> str:
        """Return health status string for readiness checks."""
        if not self._enabled:
            return "disabled"
        client = self._get_client()
        if client is None:
            return "fallback"
        try:
            return "connected" if client.ping() else "fallback"
        except Exception as exc:
            self._trip_circuit(exc)
            return "fallback"


cache_service = CacheService()
