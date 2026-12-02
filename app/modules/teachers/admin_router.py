import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.constants import MAX_PAGE_SIZE, UserRole
from app.dependencies import get_client_ip, get_db, require_roles
from app.modules.teachers import service as teacher_service
from app.modules.teachers.detail_schemas import ComprehensiveTeacherDetailResponse
from app.modules.teachers.detail_service import get_teacher_comprehensive_details
from app.modules.teachers.schemas import TeacherCreate, TeacherCreateResponse, TeacherResponse
from app.modules.users.models import User

router = APIRouter(prefix="/admin/teachers", tags=["Admin - Teachers"])


@router.get("", response_model=list[TeacherResponse])
def list_teachers(
    skip: int = Query(0, ge=0),
    limit: int = Query(MAX_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value, UserRole.TEACHER.value)),
):
    """List teachers with bounded pagination."""
    return teacher_service.list_teachers(db, skip=skip, limit=limit)


@router.post("", response_model=TeacherCreateResponse, status_code=status.HTTP_201_CREATED)
def create_teacher(
    request: Request,
    payload: TeacherCreate,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Admin creates a teacher. Generates immutable employee_code, creates invited user, sends invite."""
    return teacher_service.create_teacher(
        db, payload=payload, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.delete("/{teacher_id}")
def delete_or_deactivate_teacher(
    teacher_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Deactivate a teacher, suspend linked user account, and deactivate active class & subject assignments."""
    return teacher_service.deactivate_teacher(
        db, teacher_id=teacher_id, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.get("/{teacher_id}/details", response_model=ComprehensiveTeacherDetailResponse)
def get_teacher_details(
    teacher_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Admin 360-degree view of teacher personal, class, subject, timetable, and attendance records."""
    return get_teacher_comprehensive_details(teacher_id, db)
