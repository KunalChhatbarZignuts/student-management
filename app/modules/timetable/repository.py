"""Database persistence operations for Timetables, Shifts, Periods, and Substitutions."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.academics.structure_models import (
    Period,
    Shift,
    TeacherSubstitution,
    Timetable,
    TimetableEntry,
)


class TimetableRepository:
    """Repository encapsulating Shift, Period, Timetable, and Substitution persistence."""

    @staticmethod
    def list_shifts(db: Session) -> list[Shift]:
        return list(db.execute(select(Shift).order_by(Shift.start_time.asc())).scalars().all())

    @staticmethod
    def get_shift(db: Session, shift_id: uuid.UUID) -> Shift | None:
        return db.get(Shift, shift_id)

    @staticmethod
    def get_period(db: Session, period_id: uuid.UUID) -> Period | None:
        return db.get(Period, period_id)

    @staticmethod
    def get_timetable(db: Session, timetable_id: uuid.UUID) -> Timetable | None:
        return db.get(Timetable, timetable_id)

    @staticmethod
    def list_entries(db: Session, timetable_id: uuid.UUID) -> list[TimetableEntry]:
        return list(
            db.execute(select(TimetableEntry).where(TimetableEntry.timetable_id == timetable_id))
            .scalars()
            .all()
        )

    @staticmethod
    def get_substitution(db: Session, substitution_id: uuid.UUID) -> TeacherSubstitution | None:
        return db.get(TeacherSubstitution, substitution_id)
