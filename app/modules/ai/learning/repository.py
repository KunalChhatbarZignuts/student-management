"""Data-access helpers for the AI Personal Learning Assistant submodule."""

import uuid

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.modules.ai.learning.models import AIPracticeSession
from app.modules.students.models import Student


class LearningRepository:
    """Encapsulates direct SQLAlchemy queries for AI Learning Assistant routes."""

    @staticmethod
    def get_student_by_user(db: Session, user_id: uuid.UUID) -> Student | None:
        return db.execute(select(Student).where(Student.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def list_completed_practice_sessions(
        db: Session,
        student_id: uuid.UUID,
        limit: int = 20,
    ) -> list[AIPracticeSession]:
        return list(
            db.execute(
                select(AIPracticeSession)
                .where(
                    AIPracticeSession.student_id == student_id,
                    AIPracticeSession.completed_at.isnot(None),
                )
                .order_by(desc(AIPracticeSession.completed_at))
                .limit(limit)
            )
            .scalars()
            .all()
        )
