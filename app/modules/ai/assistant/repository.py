"""Data-access helpers for the AI Assistant submodule."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.modules.students.models import Student


class AssistantRepository:
    """Encapsulates direct SQLAlchemy lookups for AI Student Assistant routes."""

    @staticmethod
    def get_student_by_user(db: Session, user_id: uuid.UUID) -> Student | None:
        return db.execute(select(Student).where(Student.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def get_student_by_user_or_404(db: Session, user_id: uuid.UUID) -> Student:
        student = AssistantRepository.get_student_by_user(db, user_id)
        if not student:
            raise NotFoundError("Student profile record not found for authenticated user")
        return student
