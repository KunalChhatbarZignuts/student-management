"""Unit tests for MongoDB audit_logs persistence and PostgreSQL fallback."""

from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.models  # noqa: F401
from app.database.base import Base
from app.modules.audit.models import AuditLog
from app.modules.audit.repository import AuditRepository


class _FakeCollection:
    def __init__(self) -> None:
        self.docs: list[dict] = []

    def insert_one(self, doc: dict) -> None:
        self.docs.append(dict(doc))

    def count_documents(self, filt: dict) -> int:
        return len(self._filter(filt))

    def find(self, filt: dict):
        matched = self._filter(filt)
        cursor = MagicMock()
        cursor.sort.return_value = cursor
        cursor.skip.return_value = cursor
        cursor.limit.return_value = matched
        return cursor

    def _filter(self, filt: dict) -> list[dict]:
        if not filt:
            return list(self.docs)
        return [d for d in self.docs if all(d.get(k) == v for k, v in filt.items() if not isinstance(v, dict))]


def test_audit_repository_writes_and_reads_from_mongo_when_enabled():
    fake_col = _FakeCollection()
    db = MagicMock()

    with patch("app.modules.audit.repository.get_audit_collection", return_value=fake_col):
        created = AuditRepository.create_log(
            db,
            action="student_created",
            entity_type="student",
            entity_id="stu-1",
            metadata={"code": "STU-001"},
            ip="127.0.0.1",
        )
        items, total = AuditRepository.list_logs(db, action="student_created")

    assert created.action == "student_created"
    assert total == 1
    assert len(items) == 1
    assert items[0].entity_id == "stu-1"


def test_audit_repository_falls_back_to_postgresql_when_mongo_disabled():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        with patch("app.modules.audit.repository.get_audit_collection", return_value=None):
            AuditRepository.create_log(db, action="login_success", entity_type="user", ip="127.0.0.1")
            items, total = AuditRepository.list_logs(db)

        assert total == 1
        assert isinstance(items[0], AuditLog)
        assert items[0].action == "login_success"
    finally:
        db.close()
