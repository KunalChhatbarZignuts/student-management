"""Unit tests for Redis CacheService, epoch invalidation, circuit breaker, and pagination caps."""

import datetime as dt
import uuid

import redis
from pydantic import BaseModel

from app.core.cache import CacheService
from app.core.constants import MAX_PAGE_SIZE
from app.shared.pagination import paginate_query


class _FakeRedis:
    """Minimal in-memory Redis stand-in supporting ping, get, setnx, setex, incr, delete."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.fail = False

    def ping(self) -> bool:
        if self.fail:
            raise redis.ConnectionError("Simulated Redis outage")
        return True

    def get(self, key: str) -> str | None:
        if self.fail:
            raise redis.ConnectionError("Simulated Redis outage")
        return self.store.get(key)

    def setnx(self, key: str, val: str) -> bool:
        if self.fail:
            raise redis.ConnectionError("Simulated Redis outage")
        if key not in self.store:
            self.store[key] = str(val)
            return True
        return False

    def setex(self, key: str, _ttl: int, val: str) -> bool:
        if self.fail:
            raise redis.ConnectionError("Simulated Redis outage")
        self.store[key] = str(val)
        return True

    def incr(self, key: str) -> int:
        if self.fail:
            raise redis.ConnectionError("Simulated Redis outage")
        cur = int(self.store.get(key, "0")) + 1
        self.store[key] = str(cur)
        return cur

    def delete(self, key: str) -> int:
        if self.fail:
            raise redis.ConnectionError("Simulated Redis outage")
        return 1 if self.store.pop(key, None) is not None else 0


class _ItemSchema(BaseModel):
    id: int
    name: str


def test_cache_service_read_through_and_epoch_invalidation():
    fake = _FakeRedis()
    svc = CacheService(redis_url="redis://localhost:6379/0", enabled=True, default_ttl=60)
    svc._client = fake

    db_calls = 0

    def loader() -> _ItemSchema:
        nonlocal db_calls
        db_calls += 1
        return _ItemSchema(id=db_calls, name=f"student-{db_calls}")

    # 1. Cache miss loads from DB
    first = svc.get_or_set_model("students", "page1", loader, model_type=_ItemSchema)
    assert first.id == 1
    assert db_calls == 1

    # 2. Cache hit skips DB loader
    second = svc.get_or_set_model("students", "page1", loader, model_type=_ItemSchema)
    assert second.id == 1
    assert db_calls == 1

    # 3. Atomic namespace invalidation bumps epoch and reloads fresh data
    epoch = svc.invalidate_namespace("students")
    assert epoch >= 1
    third = svc.get_or_set_model("students", "page1", loader, model_type=_ItemSchema)
    assert third.id == 2
    assert db_calls == 2


def test_cache_service_circuit_breaker_graceful_degradation():
    fake = _FakeRedis()
    fake.fail = True
    svc = CacheService(redis_url="redis://localhost:6379/0", enabled=True, default_ttl=60)
    svc._client = fake

    calls = 0

    def loader() -> list[_ItemSchema]:
        nonlocal calls
        calls += 1
        return [_ItemSchema(id=10, name="fallback-row")]

    res = svc.get_or_set_model_list("teachers", "all", loader, item_type=_ItemSchema)
    assert len(res) == 1
    assert res[0].name == "fallback-row"
    assert calls == 1
    assert svc.status() == "fallback"

    # Ephemeral state falls back safely to process-local dict when Redis is down
    svc.set_ephemeral("sess:1", {"status": "ACTIVE", "ts": dt.date.today().isoformat()})
    assert svc.get_ephemeral("sess:1")["status"] == "ACTIVE"
    svc.delete_ephemeral("sess:1")
    assert svc.get_ephemeral("sess:1") is None


def test_paginate_query_caps_page_size_to_max():
    assert MAX_PAGE_SIZE == 100
    from sqlalchemy import Column, Integer, String, create_engine, select
    from sqlalchemy.orm import declarative_base, sessionmaker

    Base = declarative_base()

    class Row(Base):
        __tablename__ = "dummy_rows"
        id = Column(Integer, primary_key=True)
        name = Column(String)

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add_all([Row(id=i, name=f"r{i}") for i in range(1, 130)])
        db.commit()
        items, total, total_pages = paginate_query(db, select(Row), page=1, page_size=5000)
        assert total == 129
        assert len(items) == 100
        assert total_pages == 2
