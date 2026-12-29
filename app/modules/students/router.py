from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.constants import UserRole
from app.dependencies import get_db, require_roles
from app.modules.academics import enrollment_service
from app.modules.academics.grade_section_schemas import StudentEnrollmentHistoryItem
from app.modules.academics.schemas import (
    AttendanceSummaryResponse,
    FeeInvoiceRead,
    StudentMarkRead,
)
from app.modules.students import service as student_service
from app.modules.students.schemas import StudentDetailResponse, StudentResponse
from app.modules.users.models import User

router = APIRouter(prefix="", tags=["Students"])


@router.get("/students/me", response_model=StudentResponse)
@router.get("/student/me", response_model=StudentResponse)
def get_student_profile(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """Student endpoint: strictly returns only the authenticated student's own record."""
    student = student_service.get_student_for_user(db, current_user.id)
    return StudentResponse.model_validate(student)


@router.get("/students/profile", response_model=StudentDetailResponse)
@router.get("/students/me/profile", response_model=StudentDetailResponse)
@router.get("/student/profile", response_model=StudentDetailResponse)
def get_student_portal_profile(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """Student portal profile: returns student details, enrollment number, academic year, grade, section, class teacher."""
    return student_service.get_student_portal_profile(db, current_user)


@router.get("/students/enrollments", response_model=list[StudentEnrollmentHistoryItem])
@router.get("/students/me/enrollments", response_model=list[StudentEnrollmentHistoryItem])
@router.get("/student/enrollments", response_model=list[StudentEnrollmentHistoryItem])
def get_my_enrollments(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """Student portal endpoint: returns authenticated student's full enrollment history."""
    student = student_service.get_student_for_user(db, current_user.id)
    return enrollment_service.get_student_enrollments(student.id, db)


@router.get("/students/me/attendance", response_model=AttendanceSummaryResponse)
@router.get("/student/me/attendance", response_model=AttendanceSummaryResponse)
def get_my_attendance(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """Student endpoint: returns attendance percentage and daily logs."""
    student = student_service.get_student_for_user(db, current_user.id)
    return student_service.get_student_attendance_summary(db, student.id)


@router.get("/students/me/marks", response_model=list[StudentMarkRead])
@router.get("/student/me/marks", response_model=list[StudentMarkRead])
@router.get("/students/marks", response_model=list[StudentMarkRead])
@router.get("/student/marks", response_model=list[StudentMarkRead])
@router.get("/me/marks", response_model=list[StudentMarkRead])
def get_my_marks(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """Student endpoint: returns evaluation marks and grades computed from examination marks."""
    student = student_service.get_student_for_user(db, current_user.id)
    return student_service.get_student_marks(db, student.id)


@router.get("/students/me/fees", response_model=list[FeeInvoiceRead])
@router.get("/student/me/fees", response_model=list[FeeInvoiceRead])
@router.get("/students/fees", response_model=list[FeeInvoiceRead])
@router.get("/student/fees", response_model=list[FeeInvoiceRead])
@router.get("/me/fees", response_model=list[FeeInvoiceRead])
def get_my_fees(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """Student endpoint: returns billing invoices and tuition fee status computed dynamically from fee installments."""
    student = student_service.get_student_for_user(db, current_user.id)
    return student_service.get_student_fees(db, student.id)
