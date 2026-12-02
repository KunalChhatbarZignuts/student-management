"""Data-access helpers for the Online Classroom module."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.online_classroom.models import OnlineClass
from app.modules.students.models import Student
from app.modules.teachers.models import Teacher
from app.modules.users.models import User


class OnlineClassroomRepository:
    """Encapsulates direct SQLAlchemy lookups for Online Classroom."""

    @staticmethod
    def get_class(db: Session, class_id: uuid.UUID) -> OnlineClass | None:
        return db.get(OnlineClass, class_id)

    @staticmethod
    def get_teacher(db: Session, teacher_id: uuid.UUID) -> Teacher | None:
        return db.get(Teacher, teacher_id)

    @staticmethod
    def get_student_by_user(db: Session, user_id: uuid.UUID) -> Student | None:
        return db.execute(select(Student).where(Student.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def get_student_by_user_or_id(db: Session, target_id: uuid.UUID) -> Student | None:
        return (
            db.query(Student)
            .filter((Student.user_id == target_id) | (Student.id == target_id))
            .first()
        )

    @staticmethod
    def get_user(db: Session, user_id: uuid.UUID) -> User | None:
        return db.query(User).filter(User.id == user_id).first()

    @staticmethod
    def search_students(
        db: Session,
        *,
        search: str | None = None,
        grade_id: uuid.UUID | None = None,
        section_id: uuid.UUID | None = None,
        limit: int = 50,
    ) -> list[Student]:
        query = db.query(Student).filter(Student.status != "deleted")
        if grade_id:
            query = query.filter(Student.current_grade_id == grade_id)
        if section_id:
            query = query.filter(Student.current_section_id == section_id)
        if search:
            pattern = f"%{search.strip()}%"
            query = query.filter(
                (Student.first_name.ilike(pattern))
                | (Student.last_name.ilike(pattern))
                | (Student.student_code.ilike(pattern))
            )
        return query.limit(limit).all()
