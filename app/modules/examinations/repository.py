"""Database persistence operations for Examinations, Schedules, Marks, and Results."""

import uuid

from sqlalchemy.orm import Session

from app.modules.examinations.models import (
    Examination,
    ExaminationSchedule,
    GradingScale,
    StudentExamMark,
    StudentExamResult,
)


class ExaminationRepository:
    """Repository encapsulating Examination and Grading entities."""

    @staticmethod
    def get_examination(db: Session, examination_id: uuid.UUID) -> Examination | None:
        return db.get(Examination, examination_id)

    @staticmethod
    def get_schedule(db: Session, schedule_id: uuid.UUID) -> ExaminationSchedule | None:
        return db.get(ExaminationSchedule, schedule_id)

    @staticmethod
    def get_grading_scale(db: Session, scale_id: uuid.UUID) -> GradingScale | None:
        return db.get(GradingScale, scale_id)

    @staticmethod
    def get_mark(db: Session, mark_id: uuid.UUID) -> StudentExamMark | None:
        return db.get(StudentExamMark, mark_id)

    @staticmethod
    def get_result(db: Session, result_id: uuid.UUID) -> StudentExamResult | None:
        return db.get(StudentExamResult, result_id)
