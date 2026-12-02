"""API tests verifying pagination caps, student filters, DB saturation 503 resilience, and caching under bursts."""

import concurrent.futures
import datetime as dt
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.models  # noqa: F401
from app.core.cache import cache_service
from app.core.constants import UserRole, UserStatus
from app.core.rate_limit import limiter
from app.database.base import Base
from app.dependencies import get_current_user, get_db
from app.main import app
from app.modules.academics.structure_models import AcademicYear, Grade, Section
from app.modules.students.models import Student
from app.modules.users.models import User


@pytest.fixture
def isolated_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()
        app.dependency_overrides.clear()
        cache_service.invalidate_namespaces("students", "teachers", "academics", "parents", "users")
        limiter.reset()


@pytest.fixture
def seeded_admin_and_students(isolated_db):
    admin = User(
        id=uuid.uuid4(),
        email="admin.caps@school.local",
        role=UserRole.ADMIN.value,
        status=UserStatus.ACTIVE.value,
    )
    isolated_db.add(admin)
    ay = AcademicYear(
        id=uuid.uuid4(),
        name="2026-2027",
        start_date=dt.date(2026, 4, 1),
        end_date=dt.date(2027, 3, 31),
        status="active",
        is_current=True,
    )
    isolated_db.add(ay)
    isolated_db.flush()

    g1 = Grade(id=uuid.uuid4(), name="Grade 9", code="G9", level=9, academic_year_id=ay.id, status="active")
    g2 = Grade(id=uuid.uuid4(), name="Grade 10", code="G10", level=10, academic_year_id=ay.id, status="active")
    isolated_db.add_all([g1, g2])
    isolated_db.flush()

    s1 = Section(id=uuid.uuid4(), name="A", code="G9-A", grade_id=g1.id, academic_year_id=ay.id, class_capacity=40, status="active")
    s2 = Section(id=uuid.uuid4(), name="B", code="G10-B", grade_id=g2.id, academic_year_id=ay.id, class_capacity=40, status="active")
    isolated_db.add_all([s1, s2])
    isolated_db.flush()

    for idx in range(5):
        g, s = (g1, s1) if idx < 3 else (g2, s2)
        u = User(
            id=uuid.uuid4(),
            email=f"stu{idx}@school.local",
            role=UserRole.STUDENT.value,
            status=UserStatus.ACTIVE.value,
        )
        isolated_db.add(u)
        isolated_db.flush()
        st = Student(
            id=uuid.uuid4(),
            student_code=f"STU-CAP-{idx:03d}",
            enrollment_number=f"ENR-CAP-{idx:03d}",
            user_id=u.id,
            first_name=f"Student{idx}",
            last_name="Test",
            dob=dt.date(2012, 5, 1),
            admission_date=dt.date(2026, 4, 1),
            department="General",
            current_grade_id=g.id,
            current_section_id=s.id,
            class_name=g.name,
            section=s.name,
            status="active",
        )
        isolated_db.add(st)

    isolated_db.commit()
    return {"admin": admin, "g1": g1, "g2": g2, "s1": s1, "s2": s2}


def test_pagination_caps_reject_oversized_limits(isolated_db, seeded_admin_and_students):
    admin = seeded_admin_and_students["admin"]
    app.dependency_overrides[get_db] = lambda: isolated_db
    app.dependency_overrides[get_current_user] = lambda: admin

    client = TestClient(app)

    # Students > 100 rejected cleanly with 422
    assert client.get("/api/v1/admin/students?limit=1000").status_code == 422
    assert client.get("/api/v1/admin/students?skip=-5").status_code == 422
    assert client.get("/api/v1/admin/students?limit=0").status_code == 422

    # All other bounded list endpoints enforce le=100
    assert client.get("/api/v1/admin/teachers?limit=1000").status_code == 422
    assert client.get("/api/v1/enrollments/unassigned?limit=500").status_code == 422
    assert client.get("/api/v1/enrollments/transfers?limit=250").status_code == 422
    assert client.get("/api/v1/admin/examinations?limit=200").status_code == 422
    assert client.get("/api/v1/leaves/admin/monitoring?limit=150").status_code == 422
    assert client.get("/api/v1/absence-notifications?limit=150").status_code == 422

    # Valid <= 100 limit + grade_id/section_id filters work
    g1_id = seeded_admin_and_students["g1"].id
    res = client.get(f"/api/v1/admin/students?limit=100&grade_id={g1_id}")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 3
    assert len(body["items"]) == 3


def test_db_pool_timeout_returns_503_with_retry_after(isolated_db, seeded_admin_and_students):
    admin = seeded_admin_and_students["admin"]
    app.dependency_overrides[get_db] = lambda: isolated_db
    app.dependency_overrides[get_current_user] = lambda: admin

    client = TestClient(app, raise_server_exceptions=False)

    with patch(
        "app.modules.students.repository.StudentRepository.list_paginated",
        side_effect=SQLAlchemyTimeoutError("QueuePool limit reached"),
    ):
        cache_service.invalidate_namespace("students")
        res = client.get("/api/v1/admin/students?limit=20")

    assert res.status_code == 503
    assert res.headers.get("Retry-After") == "5"
    assert "busy" in res.json()["detail"].lower()


def test_burst_requests_served_by_cache_with_zero_500s(isolated_db, seeded_admin_and_students):
    from tests.unit.test_cache_and_resilience import _FakeRedis

    admin = seeded_admin_and_students["admin"]
    app.dependency_overrides[get_db] = lambda: isolated_db
    app.dependency_overrides[get_current_user] = lambda: admin

    fake_redis = _FakeRedis()
    orig_client = cache_service._client
    orig_enabled = cache_service._enabled
    orig_retry = cache_service._retry_after
    cache_service._client = fake_redis
    cache_service._enabled = True
    cache_service._retry_after = 0.0

    try:
        cache_service.invalidate_namespace("students")
        client = TestClient(app)

        # Warm the cache cleanly
        first = client.get("/api/v1/admin/students?skip=0&limit=20")
        assert first.status_code == 200
        assert first.json()["total"] == 5

        # Burst 60 requests concurrently with DB loader patched to prove Redis cache shields DB
        with patch(
            "app.modules.students.repository.StudentRepository.list_paginated",
            side_effect=AssertionError("DB should not be queried while cache entry is warm!"),
        ):
            def hit_api(_idx: int) -> int:
                return client.get("/api/v1/admin/students?skip=0&limit=20").status_code

            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                statuses = list(pool.map(hit_api, range(60)))

        assert all(code == 200 for code in statuses)
    finally:
        cache_service._client = orig_client
        cache_service._enabled = orig_enabled
        cache_service._retry_after = orig_retry


def test_cache_invalidates_on_student_delete_and_rate_limit_429(isolated_db, seeded_admin_and_students):
    from slowapi.util import get_remote_address
    from slowapi.wrappers import LimitGroup
    from tests.unit.test_cache_and_resilience import _FakeRedis

    admin = seeded_admin_and_students["admin"]
    app.dependency_overrides[get_db] = lambda: isolated_db
    app.dependency_overrides[get_current_user] = lambda: admin

    fake_redis = _FakeRedis()
    orig_client = cache_service._client
    orig_enabled = cache_service._enabled
    orig_retry = cache_service._retry_after
    orig_limits = limiter._default_limits

    cache_service._client = fake_redis
    cache_service._enabled = True
    cache_service._retry_after = 0.0

    try:
        cache_service.invalidate_namespace("students")
        limiter.reset()
        client = TestClient(app)

        # 1. Warm cached active student list (5 active students)
        warm = client.get("/api/v1/admin/students?status=active&skip=0&limit=20")
        assert warm.status_code == 200
        assert warm.json()["total"] == 5
        target_id = warm.json()["items"][0]["id"]

        # 2. Mutate (soft-delete student) -> triggers O(1) namespace epoch invalidation
        deleted = client.delete(f"/api/v1/admin/students/{target_id}")
        assert deleted.status_code == 200

        # 3. Subsequent read must NOT return stale total=5; reloads total=4 from DB
        after = client.get("/api/v1/admin/students?status=active&skip=0&limit=20")
        assert after.status_code == 200
        assert after.json()["total"] == 4

        # 4. Global rate limit triggers 429 + Retry-After when request quota exceeded
        limiter._default_limits = [
            LimitGroup("2/minute", get_remote_address, None, False, None, None, None, 1, False)
        ]
        limiter.reset()

        assert client.get("/api/v1/admin/students?status=active&skip=0&limit=20").status_code == 200
        assert client.get("/api/v1/admin/students?status=active&skip=0&limit=20").status_code == 200
        blocked = client.get("/api/v1/admin/students?status=active&skip=0&limit=20")
        assert blocked.status_code == 429
        assert blocked.headers.get("Retry-After") == "60"
        assert "rate limit" in blocked.json()["detail"].lower()

        # Health endpoint remains exempt even when IP bucket is saturated
        assert client.get("/health").status_code == 200
    finally:
        limiter._default_limits = orig_limits
        limiter.reset()
        cache_service._client = orig_client
        cache_service._enabled = orig_enabled
        cache_service._retry_after = orig_retry
