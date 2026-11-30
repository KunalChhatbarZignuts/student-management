import concurrent.futures
import datetime as dt
import time
import uuid
import pytest
from sqlalchemy import create_engine, select, func, and_
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.exc import IntegrityError

import app.modules.models
from app.core.config import settings
from app.db.session import SessionLocal, engine
from app.modules.auth.models import User, UserRole, UserStatus
from app.modules.students.models import Student
from app.modules.students.parent_models import Parent, ParentStudentLink
from app.modules.academics.structure_models import Grade, Section
from app.modules.academics.classroom_models import Subject
from app.modules.examinations.models import Examination, ExaminationSchedule, StudentExamMark, ExamStatus


# ---------------------------------------------------------------------------
# 1. DATABASE TRANSACTIONS & ACID TESTS
# ---------------------------------------------------------------------------

def test_transaction_atomicity_and_rollback_on_failure():
    """
    Verifies Atomicity (All or Nothing):
    If an operation fails midway in a transaction, rolling back leaves zero orphaned records.
    """
    db = SessionLocal()
    unique_suffix = uuid.uuid4().hex[:8]
    test_email = f"atomic_{unique_suffix}@school.local"
    test_code = f"STU-{unique_suffix}"

    try:
        # Step 1: Insert user
        user = User(
            id=uuid.uuid4(),
            email=test_email,
            role=UserRole.STUDENT.value,
            status=UserStatus.ACTIVE.value,
        )
        db.add(user)
        db.flush()

        # Step 2: Insert student record referencing user
        student = Student(
            id=uuid.uuid4(),
            user_id=user.id,
            student_code=test_code,
            first_name="Atomic",
            last_name="Test",
            dob=dt.date(2010, 1, 1),
            admission_date=dt.date.today(),
            department="Science",
            class_name="Grade 10",
            section="A",
        )
        db.add(student)
        db.flush()

        # Step 3: Trigger an intentional failure (simulating middle-of-request crash)
        raise RuntimeError("Intentional error to trigger rollback")

    except RuntimeError:
        db.rollback()
    finally:
        db.close()

    # Verification: Both user and student must NOT exist in the database
    verify_db = SessionLocal()
    try:
        orphan_user = verify_db.execute(select(User).where(User.email == test_email)).scalar_one_or_none()
        orphan_student = verify_db.execute(select(Student).where(Student.student_code == test_code)).scalar_one_or_none()
        assert orphan_user is None, "User record was not rolled back!"
        assert orphan_student is None, "Student record was not rolled back!"
    finally:
        verify_db.close()


def test_transaction_isolation_uncommitted_reads():
    """
    Verifies Isolation:
    Uncommitted modifications in Session A are invisible to Session B (Read Committed).
    """
    session_a = SessionLocal()
    session_b = SessionLocal()
    unique_suffix = uuid.uuid4().hex[:8]
    test_email = f"isolation_{unique_suffix}@school.local"

    try:
        # Session A adds an uncommitted user
        user_a = User(
            id=uuid.uuid4(),
            email=test_email,
            role=UserRole.STUDENT.value,
            status=UserStatus.ACTIVE.value,
        )
        session_a.add(user_a)
        session_a.flush()  # Flushed to database buffer, but NOT committed

        # Session B queries for the user
        user_b = session_b.execute(select(User).where(User.email == test_email)).scalar_one_or_none()
        assert user_b is None, "Session B suffered a dirty read of uncommitted Session A data!"

        # Session A commits
        session_a.commit()

        # Session B can now see the committed record
        user_b_after = session_b.execute(select(User).where(User.email == test_email)).scalar_one_or_none()
        assert user_b_after is not None, "Session B failed to see committed data from Session A"

    finally:
        # Cleanup
        cleanup_db = SessionLocal()
        cleanup_user = cleanup_db.execute(select(User).where(User.email == test_email)).scalar_one_or_none()
        if cleanup_user:
            cleanup_db.delete(cleanup_user)
            cleanup_db.commit()
        cleanup_db.close()
        session_a.close()
        session_b.close()


def test_integrity_constraints_enforcement():
    """
    Verifies Consistency:
    Database schema rejects duplicate unique fields and invalid foreign keys.
    """
    db = SessionLocal()
    unique_suffix = uuid.uuid4().hex[:8]
    test_email = f"duplicate_{unique_suffix}@school.local"

    # 1. Unique constraint violation on User.email
    user1 = User(id=uuid.uuid4(), email=test_email, role=UserRole.STUDENT.value, status=UserStatus.ACTIVE.value)
    user2 = User(id=uuid.uuid4(), email=test_email, role=UserRole.STUDENT.value, status=UserStatus.ACTIVE.value)

    db.add(user1)
    db.commit()

    with pytest.raises(IntegrityError):
        db.add(user2)
        db.commit()
    db.rollback()

    # 2. Foreign Key constraint violation
    invalid_user_id = uuid.uuid4()
    invalid_student = Student(
        id=uuid.uuid4(),
        user_id=invalid_user_id,
        student_code=f"FK-{unique_suffix}",
        first_name="Invalid",
        last_name="FK",
        dob=dt.date(2010, 1, 1),
        admission_date=dt.date.today(),
        class_name="Grade 10",
        section="A",
    )
    with pytest.raises(IntegrityError):
        db.add(invalid_student)
        db.commit()
    db.rollback()

    # Cleanup user1
    clean_u = db.execute(select(User).where(User.id == user1.id)).scalar_one_or_none()
    if clean_u:
        db.delete(clean_u)
        db.commit()
    db.close()


# ---------------------------------------------------------------------------
# 2. CONCURRENCY & CONNECTION POOL STRESS TESTS
# ---------------------------------------------------------------------------

def test_concurrent_multi_thread_reads():
    """
    Spawns 25 concurrent worker threads querying records simultaneously.
    Verifies zero connection pool timeouts, zero deadlocks, and thread safety.
    """
    def worker_read(worker_id: int):
        db = SessionLocal()
        try:
            # Execute multiple read queries inside each worker
            count = db.execute(select(func.count(User.id))).scalar()
            students = db.execute(select(Student).limit(5)).scalars().all()
            return {"worker_id": worker_id, "user_count": count, "student_sample": len(students)}
        finally:
            db.close()

    num_workers = 25
    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
        futures = [executor.submit(worker_read, i) for i in range(num_workers)]
        results = [f.result(timeout=10) for f in concurrent.futures.as_completed(futures)]

    assert len(results) == num_workers
    for r in results:
        assert r["user_count"] >= 0


def test_concurrent_writes_and_connection_pool_saturation():
    """
    Tests pool saturation beyond the baseline pool_size=20 (using overflow up to 30 workers).
    Each concurrent worker creates and persists a record.
    Verifies that all 30 transactions succeed and pool connections are cleanly reclaimed.
    """
    batch_tag = uuid.uuid4().hex[:6]

    def worker_write(worker_id: int):
        db = SessionLocal()
        email = f"worker_{batch_tag}_{worker_id}@school.local"
        try:
            user = User(
                id=uuid.uuid4(),
                email=email,
                role=UserRole.STUDENT.value,
                status=UserStatus.ACTIVE.value,
            )
            db.add(user)
            db.commit()
            return {"worker_id": worker_id, "user_id": user.id, "success": True}
        except Exception as e:
            db.rollback()
            return {"worker_id": worker_id, "error": str(e), "success": False}
        finally:
            db.close()

    num_workers = 30
    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
        futures = [executor.submit(worker_write, i) for i in range(num_workers)]
        results = [f.result(timeout=15) for f in concurrent.futures.as_completed(futures)]

    created_ids = [r["user_id"] for r in results if r["success"]]
    assert len(created_ids) == num_workers, f"Expected {num_workers} concurrent writes, got {len(created_ids)}"

    # Cleanup created records
    cleanup_db = SessionLocal()
    try:
        cleanup_db.query(User).filter(User.id.in_(created_ids)).delete(synchronize_session=False)
        cleanup_db.commit()
    finally:
        cleanup_db.close()


# ---------------------------------------------------------------------------
# 3. QUERY PERFORMANCE & LATENCY BENCHMARKS
# ---------------------------------------------------------------------------

def test_query_performance_multi_table_joins():
    """
    Benchmarks 4-table join performance:
    StudentExamMarks + ExaminationSchedule + Subject + Examination.
    Verifies that p95 execution latency remains strictly under 100ms SLA.
    """
    db = SessionLocal()
    latencies_ms = []

    try:
        # Run 50 iterations of the join query
        for _ in range(50):
            start = time.perf_counter()
            query = (
                select(
                    StudentExamMark.id,
                    StudentExamMark.marks_obtained,
                    Subject.name.label("subject_name"),
                    Examination.name.label("exam_name"),
                )
                .join(ExaminationSchedule, StudentExamMark.schedule_id == ExaminationSchedule.id)
                .join(Subject, ExaminationSchedule.subject_id == Subject.id)
                .join(Examination, ExaminationSchedule.examination_id == Examination.id)
                .limit(20)
            )
            db.execute(query).all()
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            latencies_ms.append(elapsed_ms)

        latencies_ms.sort()
        p50 = latencies_ms[int(len(latencies_ms) * 0.50)]
        p95 = latencies_ms[int(len(latencies_ms) * 0.95)]
        avg = sum(latencies_ms) / len(latencies_ms)

        print(f"\n[PERF] 4-Table Join Latency -> Avg: {avg:.2f}ms | p50: {p50:.2f}ms | p95: {p95:.2f}ms")
        assert p95 < 100.0, f"Query p95 latency exceeded 100ms SLA: {p95:.2f}ms"
    finally:
        db.close()


def test_query_performance_aggregation():
    """
    Benchmarks aggregate query performance (COUNT, GROUP BY).
    Verifies execution speed remains under 50ms SLA.
    """
    db = SessionLocal()
    latencies_ms = []

    try:
        for _ in range(50):
            start = time.perf_counter()
            query = (
                select(User.role, func.count(User.id))
                .group_by(User.role)
            )
            db.execute(query).all()
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            latencies_ms.append(elapsed_ms)

        latencies_ms.sort()
        p95 = latencies_ms[int(len(latencies_ms) * 0.95)]
        avg = sum(latencies_ms) / len(latencies_ms)

        print(f"\n[PERF] Aggregation Latency -> Avg: {avg:.2f}ms | p95: {p95:.2f}ms")
        assert p95 < 50.0, f"Aggregation p95 latency exceeded 50ms SLA: {p95:.2f}ms"
    finally:
        db.close()
