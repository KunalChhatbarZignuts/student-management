import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr


class StudentProfile(BaseModel):
    id: uuid.UUID
    student_code: str
    enrollment_number: str | None = None
    first_name: str
    last_name: str
    dob: date
    class_name: str
    section: str
    department: str
    guardian_name: str | None = None
    guardian_phone: str | None = None
    guardian_email: str | None = None
    admission_date: date
    status: str

    model_config = ConfigDict(from_attributes=True)


class TeacherProfile(BaseModel):
    id: uuid.UUID
    employee_code: str
    first_name: str
    last_name: str
    department: str
    phone: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ParentProfile(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    phone: str | None = None

    model_config = ConfigDict(from_attributes=True)


class UserRead(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    status: str
    admin_permissions: list[str] = []
    must_change_password: bool
    last_login_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    student: StudentProfile | None = None
    teacher: TeacherProfile | None = None
    parent: ParentProfile | None = None

    model_config = ConfigDict(from_attributes=True)


class PaginatedUsersResponse(BaseModel):
    items: list[UserRead]
    total: int
    skip: int
    limit: int


class UserStatusUpdateResponse(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    status: str
    message: str


class ResendInviteResponse(BaseModel):
    message: str
    invite_token: str
    expires_at: datetime


class TriggerPasswordResetResponse(BaseModel):
    message: str


class CreateAdminRequest(BaseModel):
    email: EmailStr
    first_name: str | None = None
    last_name: str | None = None
    permissions: list[str] = []
    password: str | None = None


class UpdateAdminPermissionsRequest(BaseModel):
    permissions: list[str]


class SystemOverviewResponse(BaseModel):
    total_admins: int
    active_admins: int
    invited_admins: int
    total_teachers: int
    total_students: int
    total_parents: int
    total_users: int
    system_status: str = "healthy"
