"""User persistence and query operations."""

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.constants import UserRole, UserStatus
from app.modules.users.models import User


class UserRepository:
    """Repository encapsulating database queries for User entities."""

    @staticmethod
    def get_by_id(db: Session, user_id: uuid.UUID) -> User | None:
        return db.get(User, user_id)

    @staticmethod
    def get_by_email(db: Session, email: str) -> User | None:
        return db.execute(
            select(User).where(func.lower(User.email) == email.strip().lower())
        ).scalar_one_or_none()

    @staticmethod
    def count_by_role_and_status(
        db: Session, role: str | None = None, status: str | None = None
    ) -> int:
        stmt = select(func.count(User.id))
        if role:
            stmt = stmt.where(User.role == role)
        if status:
            stmt = stmt.where(User.status == status)
        return db.scalar(stmt) or 0

    @staticmethod
    def get_system_counts(db: Session) -> dict[str, int]:
        return {
            "total_admins": UserRepository.count_by_role_and_status(db, UserRole.ADMIN.value),
            "active_admins": UserRepository.count_by_role_and_status(
                db, UserRole.ADMIN.value, UserStatus.ACTIVE.value
            ),
            "invited_admins": UserRepository.count_by_role_and_status(
                db, UserRole.ADMIN.value, UserStatus.INVITED.value
            ),
            "total_teachers": UserRepository.count_by_role_and_status(db, UserRole.TEACHER.value),
            "total_students": UserRepository.count_by_role_and_status(db, UserRole.STUDENT.value),
            "total_parents": UserRepository.count_by_role_and_status(db, UserRole.PARENT.value),
            "total_users": UserRepository.count_by_role_and_status(db),
        }

    @staticmethod
    def add(db: Session, user: User, *, flush: bool = True) -> User:
        db.add(user)
        if flush:
            db.flush()
        return user

    @staticmethod
    def list_paginated(
        db: Session,
        *,
        role: str | None = None,
        status: str | None = None,
        search: str | None = None,
        skip: int = 0,
        limit: int = 20,
    ) -> tuple[list[User], int]:
        from app.modules.students.models import Student
        from app.modules.parents.models import Parent
        from app.modules.teachers.models import Teacher

        query = select(User)
        if role:
            query = query.where(User.role == role.lower())
        if status:
            query = query.where(User.status == status.lower())

        query = query.options(
            joinedload(User.student),
            joinedload(User.teacher),
            joinedload(User.parent),
        )

        if search:
            s = f"%{search.strip().lower()}%"
            query = (
                query.outerjoin(Student, User.id == Student.user_id)
                .outerjoin(Teacher, User.id == Teacher.user_id)
                .outerjoin(Parent, User.id == Parent.user_id)
                .where(
                    or_(
                        User.email.ilike(s),
                        Student.first_name.ilike(s),
                        Student.last_name.ilike(s),
                        func.concat(Student.first_name, " ", Student.last_name).ilike(s),
                        Student.student_code.ilike(s),
                        Student.enrollment_number.ilike(s),
                        Teacher.first_name.ilike(s),
                        Teacher.last_name.ilike(s),
                        func.concat(Teacher.first_name, " ", Teacher.last_name).ilike(s),
                        Parent.first_name.ilike(s),
                        Parent.last_name.ilike(s),
                        func.concat(Parent.first_name, " ", Parent.last_name).ilike(s),
                    )
                )
            )

        count_query = select(func.count()).select_from(query.distinct().subquery())
        total = db.scalar(count_query) or 0
        users = (
            db.execute(query.distinct().order_by(User.created_at.desc()).offset(skip).limit(limit))
            .scalars()
            .all()
        )
        return list(users), total
