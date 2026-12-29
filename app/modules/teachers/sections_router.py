import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.dependencies import get_current_teacher, get_db
from app.modules.academics.grade_section_schemas import (
    SectionStudentsResponse,
    TeacherMySectionsResponse,
)
from app.modules.teachers import assignment_service as teacher_assignment_service
from app.modules.teachers import service as teacher_service
from app.modules.teachers.models import Teacher

router = APIRouter(prefix="/teacher", tags=["Teacher - Sections & Rosters"])


@router.get("/my-sections", response_model=TeacherMySectionsResponse)
def get_my_sections(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Retrieve all sections assigned to the logged-in teacher (Class Teacher or Grade Coordinator)."""
    return teacher_assignment_service.get_teacher_assigned_sections(teacher.id, db)


@router.get("/sections/{section_id}/students", response_model=SectionStudentsResponse)
def get_my_section_students(
    section_id: uuid.UUID,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Retrieve enrolled student roster for an authorized section."""
    return teacher_service.get_authorized_section_students(
        db, section_id=section_id, teacher_id=teacher.id
    )
