"""Business workflows for Teacher administration and self-service endpoints."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.core.constants import UserRole, UserStatus
from app.core.exceptions import ConflictError, NotFoundError
from app.core.security import generate_secure_token, hash_token
from app.integrations.email import send_invite_email
from app.modules.audit.id_generator import generate_employee_code
from app.modules.audit.service import log_action
from app.modules.auth import service as auth_service
from app.modules.students.schemas import StudentResponse
from app.modules.teachers.ext_schemas import MissingStudentRequest, MissingStudentResponse, TeacherClassesResponse
from app.modules.teachers.models import Teacher
from app.modules.teachers.repository import TeacherRepository
from app.modules.teachers.schemas import TeacherCreate, TeacherCreateResponse, TeacherResponse
from app.modules.users import service as users_service
from app.modules.users.models import User


def get_teacher_by_user_id(db: Session, user_id: uuid.UUID) -> Teacher | None:
    """Public service lookup for resolving a Teacher profile from a user UUID."""
    return TeacherRepository.get_by_user_id(db, user_id)


def list_teachers(db: Session, *, skip: int = 0, limit: int = 100) -> list[TeacherResponse]:
    from app.core.cache import cache_service

    key = cache_service.build_key(skip=skip, limit=limit)

    def _load() -> list[TeacherResponse]:
        teachers = TeacherRepository.list_all(db, skip=skip, limit=limit)
        return [TeacherResponse.model_validate(t) for t in teachers]

    return cache_service.get_or_set_model_list(
        "teachers",
        key,
        _load,
        item_type=TeacherResponse,
        ttl=60,
    )


def create_teacher(
    db: Session, *, payload: TeacherCreate, actor_user_id: uuid.UUID, ip: str | None
) -> TeacherCreateResponse:
    if users_service.get_user_by_email(db, payload.email):
        raise ConflictError("A user with this email already exists")

    employee_code = generate_employee_code(db)
    user = User(
        email=payload.email.lower(),
        role=UserRole.TEACHER.value,
        status=UserStatus.INVITED.value,
        password_hash=None,
    )
    users_service.create_user_account(db, user, flush=True)

    teacher = Teacher(
        employee_code=employee_code,
        user_id=user.id,
        first_name=payload.first_name,
        last_name=payload.last_name,
        department=payload.department,
        phone=payload.phone,
    )
    db.add(teacher)
    db.flush()

    raw_invite_token = generate_secure_token()
    invite_expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.INVITE_EXPIRE_HOURS)
    auth_service.create_user_invite(
        db,
        user_id=user.id,
        token_hash=hash_token(raw_invite_token),
        expires_at=invite_expires_at,
    )
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("teachers", "users")

    send_invite_email(user.email, raw_invite_token)
    log_action(
        db,
        actor_user_id=actor_user_id,
        action="user_created",
        entity_type="teacher",
        entity_id=str(teacher.id),
        metadata={"employee_code": employee_code, "email": user.email},
        ip=ip,
    )

    return TeacherCreateResponse(
        teacher=TeacherResponse.model_validate(teacher),
        user_status=user.status,
        invite_expires_at=invite_expires_at,
        invite_token=raw_invite_token,
    )


def deactivate_teacher(
    db: Session, *, teacher_id: uuid.UUID, actor_user_id: uuid.UUID, ip: str | None
) -> dict[str, str]:
    teacher = TeacherRepository.get_by_id(db, teacher_id)
    if not teacher:
        raise NotFoundError("Teacher not found")

    if teacher.user_id:
        user = users_service.get_user_by_id(db, teacher.user_id)
        if user:
            user.status = UserStatus.SUSPENDED.value
            auth_service.revoke_all_user_tokens(db, user.id)

    for ta in TeacherRepository.list_active_class_assignments(db, teacher.id):
        ta.is_active = False
        ta.status = "inactive"

    for ts in TeacherRepository.list_active_subject_assignments(db, teacher.id):
        ts.status = "inactive"

    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("teachers", "users", "academics", "timetable")

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="teacher_deactivated",
        entity_type="teacher",
        entity_id=str(teacher.id),
        ip=ip,
    )
    return {"message": f"Teacher {teacher.first_name} {teacher.last_name} deactivated successfully"}


def submit_missing_student_request(
    db: Session, *, payload: MissingStudentRequest, actor_user_id: uuid.UUID, ip: str | None
) -> MissingStudentResponse:
    req_id = uuid.uuid4()
    log_action(
        db,
        actor_user_id=actor_user_id,
        action="missing_student_reported",
        entity_type="missing_student_request",
        entity_id=str(req_id),
        metadata={
            "student_name": payload.student_name,
            "class_name": payload.class_name,
            "section": payload.section,
            "notes": payload.notes,
        },
        ip=ip,
    )
    return MissingStudentResponse(
        message="Missing student request submitted successfully to administrators.",
        request_id=req_id,
    )


def get_teacher_department_classes(db: Session, user_id: uuid.UUID) -> TeacherClassesResponse:
    teacher = TeacherRepository.get_by_user_id(db, user_id)
    if not teacher:
        raise NotFoundError("Teacher profile not found")
    students = TeacherRepository.list_students_by_department(db, teacher.department)
    return TeacherClassesResponse(
        department=teacher.department,
        students=[StudentResponse.model_validate(s) for s in students],
    )


def get_authorized_section_students(
    db: Session, *, section_id: uuid.UUID, teacher_id: uuid.UUID
):
    from app.modules.academics import enrollment_service

    section = TeacherRepository.has_section_access(db, teacher_id, section_id)
    if not section:
        raise NotFoundError("Section not found or not assigned to teacher")
    return enrollment_service.get_section_students(section_id, db)
