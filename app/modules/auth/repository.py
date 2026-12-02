"""Persistence operations for auth sessions, refresh tokens, invites, and password resets."""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.auth.invite_models import Invite
from app.modules.auth.password_reset_models import PasswordReset
from app.modules.auth.refresh_token_models import RefreshToken
from app.modules.users.models import User


class AuthTokenRepository:
    """Repository encapsulating RefreshToken, Invite, and PasswordReset persistence."""

    @staticmethod
    def get_refresh_by_hash(db: Session, token_hash: str) -> RefreshToken | None:
        return db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        ).scalar_one_or_none()

    @staticmethod
    def add_refresh_token(db: Session, token: RefreshToken) -> RefreshToken:
        db.add(token)
        db.commit()
        db.refresh(token)
        return token

    @staticmethod
    def list_active_family_tokens(db: Session, family_id: uuid.UUID) -> list[RefreshToken]:
        return list(
            db.execute(
                select(RefreshToken).where(
                    RefreshToken.family_id == family_id,
                    RefreshToken.revoked_at.is_(None),
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    def list_active_user_tokens(db: Session, user_id: uuid.UUID) -> list[RefreshToken]:
        return list(
            db.execute(
                select(RefreshToken).where(
                    RefreshToken.user_id == user_id,
                    RefreshToken.revoked_at.is_(None),
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    def get_invite_by_hash(db: Session, token_hash: str) -> Invite | None:
        return db.execute(select(Invite).where(Invite.token_hash == token_hash)).scalar_one_or_none()

    @staticmethod
    def create_invite(
        db: Session,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> Invite:
        invite = Invite(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
        db.add(invite)
        db.flush()
        return invite

    @staticmethod
    def invalidate_open_invites(db: Session, user_id: uuid.UUID, now: datetime) -> None:
        invites = (
            db.execute(
                select(Invite).where(Invite.user_id == user_id, Invite.used_at.is_(None))
            )
            .scalars()
            .all()
        )
        for inv in invites:
            inv.used_at = now

    @staticmethod
    def get_password_reset_by_hash(db: Session, token_hash: str) -> PasswordReset | None:
        return db.execute(
            select(PasswordReset).where(PasswordReset.token_hash == token_hash)
        ).scalar_one_or_none()

    @staticmethod
    def create_password_reset(
        db: Session,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> PasswordReset:
        entry = PasswordReset(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
        db.add(entry)
        db.flush()
        return entry


class IdentifierLookupRepository:
    """Repository resolving multi-identifier login strings to User accounts."""

    @staticmethod
    def find_user_by_identifier(db: Session, identifier: str) -> User | None:
        from app.modules.students.models import Student
        from app.modules.parents.models import Parent
        from app.modules.teachers.models import Teacher

        ident = identifier.strip()

        user = db.execute(
            select(User).where(func.lower(User.email) == ident.lower())
        ).scalar_one_or_none()
        if user:
            return user

        student_by_enrollment = db.execute(
            select(Student).where(func.lower(Student.enrollment_number) == ident.lower())
        ).scalar_one_or_none()
        if student_by_enrollment:
            return db.get(User, student_by_enrollment.user_id)

        student = db.execute(select(Student).where(Student.student_code == ident)).scalar_one_or_none()
        if student:
            return db.get(User, student.user_id)

        teacher = db.execute(select(Teacher).where(Teacher.employee_code == ident)).scalar_one_or_none()
        if teacher:
            return db.get(User, teacher.user_id)

        parent = db.execute(select(Parent).where(Parent.phone == ident)).scalar_one_or_none()
        if parent:
            return db.get(User, parent.user_id)

        return None
