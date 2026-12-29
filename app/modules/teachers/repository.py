"""Database persistence operations for Teachers."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.academics.classroom_models import TeacherAssignment
from app.modules.academics.structure_models import Grade, Section, TeacherSubject
from app.modules.students.models import Student
from app.modules.teachers.models import Teacher


class TeacherRepository:
    """Repository encapsulating Teacher queries and assignments."""

    @staticmethod
    def get_by_id(db: Session, teacher_id: uuid.UUID) -> Teacher | None:
        return db.get(Teacher, teacher_id)

    @staticmethod
    def get_by_user_id(db: Session, user_id: uuid.UUID) -> Teacher | None:
        return db.execute(select(Teacher).where(Teacher.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def list_all(db: Session, *, skip: int = 0, limit: int = 100) -> list[Teacher]:
        return list(
            db.execute(
                select(Teacher)
                .order_by(Teacher.first_name, Teacher.last_name)
                .offset(skip)
                .limit(limit)
            )
            .scalars()
            .all()
        )

    @staticmethod
    def list_students_by_department(db: Session, department: str) -> list[Student]:
        return list(
            db.execute(select(Student).where(Student.department == department)).scalars().all()
        )

    @staticmethod
    def list_active_class_assignments(db: Session, teacher_id: uuid.UUID) -> list[TeacherAssignment]:
        return list(
            db.execute(
                select(TeacherAssignment).where(
                    TeacherAssignment.teacher_id == teacher_id,
                    TeacherAssignment.is_active.is_(True),
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    def list_active_subject_assignments(db: Session, teacher_id: uuid.UUID) -> list[TeacherSubject]:
        return list(
            db.execute(
                select(TeacherSubject).where(
                    TeacherSubject.teacher_id == teacher_id,
                    TeacherSubject.status == "active",
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    def has_section_access(db: Session, teacher_id: uuid.UUID, section_id: uuid.UUID) -> Section:
        section = db.get(Section, section_id)
        if not section or section.status != "active":
            return None  # type: ignore[return-value]
        is_class_teacher = (
            db.execute(
                select(TeacherAssignment).where(
                    TeacherAssignment.teacher_id == teacher_id,
                    TeacherAssignment.section_id == section.id,
                    TeacherAssignment.is_active.is_(True),
                )
            )
            .scalars()
            .first()
        )
        grade = db.get(Grade, section.grade_id)
        is_coordinator = grade and grade.coordinator_teacher_id == teacher_id
        if not is_class_teacher and not is_coordinator:
            return None  # type: ignore[return-value]
        return section
