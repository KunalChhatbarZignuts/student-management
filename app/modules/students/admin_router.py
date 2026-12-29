import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, UserRole
from app.dependencies import get_client_ip, get_db, require_roles
from app.modules.academics import enrollment_service
from app.modules.academics.grade_section_schemas import (
    StudentEnrollPayload,
    StudentEnrollmentHistoryItem,
    StudentPromotePayload,
    StudentTransferPayload,
)
from app.modules.students import service as student_service
from app.modules.students.detail_schemas import ComprehensiveStudentDetailResponse
from app.modules.students.schemas import (
    PaginatedStudentsResponse,
    StudentCreate,
    StudentCreateResponse,
    StudentDeleteResponse,
    StudentDetailResponse,
    StudentResponse,
    StudentUpdatePayload,
)
from app.modules.users.models import User

router = APIRouter(prefix="/admin/students", tags=["Admin - Students"])


@router.post("", response_model=StudentCreateResponse, status_code=status.HTTP_201_CREATED)
def create_student(
    request: Request,
    payload: StudentCreate,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Admin creates a student with mandatory Academic Year, Grade, and Section assignment."""
    return student_service.create_student(
        db, payload=payload, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.get("", response_model=PaginatedStudentsResponse)
def list_students(
    search: str | None = None,
    status: str | None = None,
    grade_id: uuid.UUID | None = None,
    section_id: uuid.UUID | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Admin Directory listing for all students with enrollment numbers, filters, and pagination."""
    return student_service.list_students(
        db,
        search=search,
        status_filter=status,
        grade_id=grade_id,
        section_id=section_id,
        skip=skip,
        limit=limit,
    )


@router.get("/{student_id}", response_model=StudentResponse)
def get_student(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Admin Details page: get single student record by internal ID."""
    return student_service.get_student(db, student_id)


@router.patch("/{student_id}", response_model=StudentDetailResponse)
def update_student(
    student_id: uuid.UUID,
    payload: StudentUpdatePayload,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Admin Edit Student: updates student personal details and handles transfer preserving history."""
    return student_service.update_student(
        db, student_id=student_id, payload=payload, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.get("/{student_id}/profile", response_model=StudentDetailResponse)
def get_student_profile_admin(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Admin Student Profile view: includes active enrollment, academic year, grade, section, and class teacher."""
    return student_service.get_student_profile_admin(db, student_id)


@router.post("/{student_id}/enroll", response_model=StudentEnrollmentHistoryItem)
def enroll_student(
    student_id: uuid.UUID,
    payload: StudentEnrollPayload,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Enroll student into an active Grade and Section for an academic year."""
    return enrollment_service.enroll_student(student_id, payload, current_user.id, get_client_ip(request), db)


@router.post("/{student_id}/transfer", response_model=StudentEnrollmentHistoryItem)
@router.post("/{student_id}/transfer-section", response_model=StudentEnrollmentHistoryItem)
def transfer_student(
    student_id: uuid.UUID,
    payload: StudentTransferPayload,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Transfer student to another section, or assign/enroll if student has no active enrollment."""
    return student_service.transfer_or_assign_student(
        db, student_id=student_id, payload=payload, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.post("/{student_id}/promote", response_model=StudentEnrollmentHistoryItem)
def promote_student(
    student_id: uuid.UUID,
    payload: StudentPromotePayload,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Promote student to the next academic grade and section."""
    return enrollment_service.promote_student(student_id, payload, current_user.id, get_client_ip(request), db)


@router.get("/{student_id}/enrollments", response_model=list[StudentEnrollmentHistoryItem])
def get_student_enrollments(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """View complete academic enrollment history of a student."""
    return enrollment_service.get_student_enrollments(student_id, db)


@router.get("/{student_id}/details", response_model=ComprehensiveStudentDetailResponse)
def get_student_details(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Admin centralized 360-degree view of all student records across all domains."""
    return student_service.get_student_comprehensive_details(student_id, db)


@router.delete("/{student_id}", response_model=StudentDeleteResponse)
def delete_student(
    student_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Delete (deactivate) a student, deactivate linked user account, revoke portal tokens, and unlink parents."""
    return student_service.delete_student(
        db, student_id=student_id, actor_user_id=current_user.id, ip=get_client_ip(request)
    )
