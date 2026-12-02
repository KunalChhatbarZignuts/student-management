"""Database persistence operations for Attendance and Leaves."""

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.attendance.leave_models import StudentLeaveApplication
from app.modules.attendance.models import AttendanceRecord, AttendanceSession


class AttendanceRepository:
    """Repository encapsulating AttendanceSession, AttendanceRecord, and Leave queries."""

    @staticmethod
    def get_session(db: Session, session_id: uuid.UUID) -> AttendanceSession | None:
        return db.get(AttendanceSession, session_id)

    @staticmethod
    def get_session_by_section_date(
        db: Session, *, section_id: uuid.UUID, target_date: date
    ) -> AttendanceSession | None:
        return db.execute(
            select(AttendanceSession).where(
                AttendanceSession.class_id == section_id,
                AttendanceSession.date == target_date,
            )
        ).scalar_one_or_none()

    @staticmethod
    def get_leave_by_id(db: Session, leave_id: uuid.UUID) -> StudentLeaveApplication | None:
        return db.get(StudentLeaveApplication, leave_id)
