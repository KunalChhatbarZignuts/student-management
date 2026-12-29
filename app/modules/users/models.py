import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import UserRole, UserStatus
from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.modules.audit.models import AuditLog
    from app.modules.auth.invite_models import Invite
    from app.modules.auth.password_reset_models import PasswordReset
    from app.modules.auth.refresh_token_models import RefreshToken
    from app.modules.parents.models import Parent
    from app.modules.students.models import Student
    from app.modules.teachers.models import Teacher


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=UserStatus.PENDING.value)
    admin_permissions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    student: Mapped["Student | None"] = relationship("Student", back_populates="user", uselist=False)
    teacher: Mapped["Teacher | None"] = relationship("Teacher", back_populates="user", uselist=False)
    parent: Mapped["Parent | None"] = relationship("Parent", back_populates="user", uselist=False)
    invites: Mapped[list["Invite"]] = relationship("Invite", back_populates="user")
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship("RefreshToken", back_populates="user")
    password_resets: Mapped[list["PasswordReset"]] = relationship("PasswordReset", back_populates="user")
    audit_logs: Mapped[list["AuditLog"]] = relationship("AuditLog", back_populates="actor")


__all__ = ["User", "UserRole", "UserStatus"]
