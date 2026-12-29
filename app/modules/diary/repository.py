"""Data-access helpers for the Diary module."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.modules.academics.classroom_models import Subject, TeacherAssignment
from app.modules.academics.structure_models import Section, TeacherSubject
from app.modules.diary.models import DiaryConversation, DiaryEntry
from app.modules.parents.models import Parent, ParentStudentLink
from app.modules.students.models import Student
from app.modules.teachers.models import Teacher


class DiaryRepository:
    """Encapsulates SQLAlchemy queries for diary profiles, context, and conversations."""

    @staticmethod
    def get_teacher_by_user(db: Session, user_id: uuid.UUID) -> Teacher | None:
        return db.execute(select(Teacher).where(Teacher.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def get_first_teacher(db: Session) -> Teacher | None:
        return db.execute(select(Teacher)).scalars().first()

    @staticmethod
    def get_student_by_user(db: Session, user_id: uuid.UUID) -> Student | None:
        return db.execute(select(Student).where(Student.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def get_student(db: Session, student_id: uuid.UUID) -> Student | None:
        return db.get(Student, student_id)

    @staticmethod
    def get_parent_by_user(db: Session, user_id: uuid.UUID) -> Parent | None:
        return db.execute(select(Parent).where(Parent.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def get_active_parent_link_for_student(
        db: Session,
        student_id: uuid.UUID,
    ) -> ParentStudentLink | None:
        return db.execute(
            select(ParentStudentLink).where(
                ParentStudentLink.student_id == student_id,
                ParentStudentLink.status == "active",
            )
        ).scalars().first()

    @staticmethod
    def list_sections_with_grade(db: Session, limit: int | None = None) -> list[Section]:
        stmt = select(Section).options(joinedload(Section.grade)).order_by(Section.name.asc())
        if limit is not None:
            stmt = stmt.limit(limit)
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def list_subjects(db: Session, limit: int | None = None) -> list[Subject]:
        stmt = select(Subject).order_by(Subject.name.asc())
        if limit is not None:
            stmt = stmt.limit(limit)
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def list_students(db: Session, limit: int | None = None) -> list[Student]:
        stmt = select(Student).order_by(Student.first_name.asc())
        if limit is not None:
            stmt = stmt.limit(limit)
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def list_students_by_section_ids(db: Session, section_ids: list[uuid.UUID]) -> list[Student]:
        if not section_ids:
            return []
        return list(
            db.execute(
                select(Student)
                .where(Student.current_section_id.in_(section_ids))
                .order_by(Student.first_name.asc())
            )
            .scalars()
            .all()
        )

    @staticmethod
    def list_teacher_assignments(db: Session, teacher_id: uuid.UUID) -> list[TeacherAssignment]:
        return list(
            db.execute(
                select(TeacherAssignment)
                .options(
                    joinedload(TeacherAssignment.section).joinedload(Section.grade),
                    joinedload(TeacherAssignment.subject),
                )
                .where(
                    TeacherAssignment.teacher_id == teacher_id,
                    TeacherAssignment.status == "active",
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    def list_teacher_subjects(db: Session, teacher_id: uuid.UUID) -> list[TeacherSubject]:
        return list(
            db.execute(
                select(TeacherSubject)
                .options(
                    joinedload(TeacherSubject.subject),
                    joinedload(TeacherSubject.grade),
                    joinedload(TeacherSubject.section),
                )
                .where(TeacherSubject.teacher_id == teacher_id)
            )
            .scalars()
            .all()
        )

    @staticmethod
    def get_conversation_with_details(
        db: Session,
        conversation_id: uuid.UUID,
    ) -> DiaryConversation | None:
        return (
            db.execute(
                select(DiaryConversation)
                .options(
                    joinedload(DiaryConversation.diary_entry).joinedload(DiaryEntry.teacher),
                    joinedload(DiaryConversation.student),
                    joinedload(DiaryConversation.parent),
                    joinedload(DiaryConversation.messages),
                    joinedload(DiaryConversation.resolved_by),
                )
                .where(DiaryConversation.id == conversation_id)
            )
            .unique()
            .scalar_one_or_none()
        )
