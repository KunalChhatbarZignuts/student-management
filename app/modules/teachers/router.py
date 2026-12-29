
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.constants import UserRole
from app.dependencies import get_client_ip, get_db, require_roles
from app.modules.teachers import service as teacher_service
from app.modules.teachers.ext_schemas import MissingStudentRequest, MissingStudentResponse, TeacherClassesResponse
from app.modules.users.models import User

router = APIRouter(prefix="/teachers", tags=["Teachers"])


@router.post("/missing-student-request", response_model=MissingStudentResponse)
def submit_missing_student_request(
    request: Request,
    payload: MissingStudentRequest,
    current_user: User = Depends(require_roles(UserRole.TEACHER.value)),
    db: Session = Depends(get_db),
):
    """Teacher submits a request to admins for a student missing from their roster."""
    return teacher_service.submit_missing_student_request(
        db, payload=payload, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.get("/me/classes", response_model=TeacherClassesResponse)
def get_my_classes(
    current_user: User = Depends(require_roles(UserRole.TEACHER.value)),
    db: Session = Depends(get_db),
):
    """Teacher endpoint: strictly scoped to students in the teacher's department."""
    return teacher_service.get_teacher_department_classes(db, current_user.id)
