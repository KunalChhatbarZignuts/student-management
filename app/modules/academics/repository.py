"""Database persistence operations for Academic Years, Grades, Sections, and Calendar."""

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.academics.structure_models import AcademicYear, Grade, Section


class AcademicsRepository:
    """Repository encapsulating shared Academic Structure persistence."""

    @staticmethod
    def get_active_academic_year(db: Session) -> AcademicYear | None:
        ay = db.execute(select(AcademicYear).where(AcademicYear.is_current.is_(True))).scalars().first()
        if not ay:
            ay = db.execute(select(AcademicYear).order_by(AcademicYear.start_date.desc())).scalars().first()
        return ay

    @staticmethod
    def list_active_academic_years(db: Session) -> list[AcademicYear]:
        return list(
            db.execute(
                select(AcademicYear)
                .where(AcademicYear.status == "active")
                .order_by(AcademicYear.start_date.desc())
            )
            .scalars()
            .all()
        )

    @staticmethod
    def ensure_default_academic_year(db: Session) -> list[AcademicYear]:
        years = AcademicsRepository.list_active_academic_years(db)
        if not years:
            default_year = AcademicYear(
                name="2026-2027",
                start_date=date(2026, 9, 1),
                end_date=date(2027, 6, 30),
                is_current=True,
                status="active",
            )
            db.add(default_year)
            db.commit()
            db.refresh(default_year)
            years = [default_year]
        return years

    @staticmethod
    def get_grade(db: Session, grade_id: uuid.UUID) -> Grade | None:
        return db.get(Grade, grade_id)

    @staticmethod
    def get_section(db: Session, section_id: uuid.UUID) -> Section | None:
        return db.get(Section, section_id)
