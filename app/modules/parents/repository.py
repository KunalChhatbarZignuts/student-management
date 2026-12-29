"""Database persistence operations for Parents and ParentStudentLink relationships."""

import uuid

from sqlalchemy import String, case, func, or_, select
from sqlalchemy.orm import Session

from app.modules.academics.classroom_models import Subject, TeacherAssignment
from app.modules.academics.structure_models import StudentEnrollment
from app.modules.attendance.models import AttendanceRecord
from app.modules.examinations.models import Examination, ExaminationSchedule, StudentExamMark
from app.modules.fees.models import FeeInstallment, StudentFeeAssignment
from app.modules.parents.models import Parent, ParentStudentLink
from app.modules.students.models import Student
from app.modules.users.models import User


class ParentRepository:
    """Repository encapsulating Parent and ParentStudentLink persistence."""

    @staticmethod
    def get_by_id(db: Session, parent_id: uuid.UUID) -> Parent | None:
        return db.get(Parent, parent_id)

    @staticmethod
    def get_by_user_id(db: Session, user_id: uuid.UUID) -> Parent | None:
        return db.execute(select(Parent).where(Parent.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def list_paginated(
        db: Session,
        *,
        skip: int = 0,
        limit: int = 50,
        search: str | None = None,
        status: str | None = None,
    ) -> tuple[list[Parent], int]:
        query = select(Parent).join(User, Parent.user_id == User.id)
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.where(
                or_(
                    Parent.first_name.ilike(term),
                    Parent.last_name.ilike(term),
                    func.concat(Parent.first_name, " ", Parent.last_name).ilike(term),
                    Parent.phone.ilike(term),
                    User.email.ilike(term),
                )
            )
        if status and status.strip():
            query = query.where(User.status == status.strip().lower())

        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        parents = (
            db.execute(query.order_by(Parent.created_at.desc()).offset(skip).limit(limit))
            .scalars()
            .all()
        )
        return list(parents), total

    @staticmethod
    def list_active_links_for_parent(db: Session, parent_id: uuid.UUID) -> list[ParentStudentLink]:
        return list(
            db.execute(
                select(ParentStudentLink).where(
                    ParentStudentLink.parent_id == parent_id,
                    ParentStudentLink.status == "active",
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    def list_active_links_for_student(db: Session, student_id: uuid.UUID) -> list[ParentStudentLink]:
        return list(
            db.execute(
                select(ParentStudentLink).where(
                    ParentStudentLink.student_id == student_id,
                    ParentStudentLink.status == "active",
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    def get_active_link(db: Session, parent_id: uuid.UUID, student_id: uuid.UUID) -> ParentStudentLink | None:
        return db.execute(
            select(ParentStudentLink).where(
                ParentStudentLink.parent_id == parent_id,
                ParentStudentLink.student_id == student_id,
                ParentStudentLink.status == "active",
            )
        ).scalar_one_or_none()

    @staticmethod
    def get_link(db: Session, parent_id: uuid.UUID, student_id: uuid.UUID) -> ParentStudentLink | None:
        return db.execute(
            select(ParentStudentLink).where(
                ParentStudentLink.parent_id == parent_id,
                ParentStudentLink.student_id == student_id,
            )
        ).scalar_one_or_none()

    @staticmethod
    def get_other_active_link(
        db: Session, *, student_id: uuid.UUID, exclude_parent_id: uuid.UUID
    ) -> ParentStudentLink | None:
        return db.execute(
            select(ParentStudentLink).where(
                ParentStudentLink.student_id == student_id,
                ParentStudentLink.parent_id != exclude_parent_id,
                ParentStudentLink.status == "active",
            )
        ).scalar_one_or_none()

    @staticmethod
    def list_unlinked_students(db: Session, search: str | None = None) -> list[Student]:
        linked_subquery = select(ParentStudentLink.student_id).where(ParentStudentLink.status == "active")
        query = select(Student).where(Student.id.not_in(linked_subquery))
        if search and search.strip():
            s = f"%{search.strip().lower()}%"
            query = query.where(
                (Student.first_name.ilike(s))
                | (Student.last_name.ilike(s))
                | (Student.student_code.ilike(s))
                | (Student.enrollment_number.ilike(s))
            )
        return list(db.execute(query.order_by(Student.first_name.asc())).scalars().all())

    @staticmethod
    def get_latest_active_enrollment(db: Session, student_id: uuid.UUID) -> StudentEnrollment | None:
        return (
            db.execute(
                select(StudentEnrollment)
                .where(
                    StudentEnrollment.student_id == student_id,
                    StudentEnrollment.status == "ACTIVE",
                )
                .order_by(StudentEnrollment.created_at.desc())
            )
            .scalars()
            .first()
        )

    @staticmethod
    def list_attendance_records(db: Session, student_id: uuid.UUID) -> list[AttendanceRecord]:
        return list(
            db.execute(
                select(AttendanceRecord)
                .where(AttendanceRecord.student_id == student_id)
                .order_by(AttendanceRecord.date.desc())
            )
            .scalars()
            .all()
        )

    @staticmethod
    def list_exam_marks_rows(db: Session, student_id: uuid.UUID) -> list[dict]:
        return list(
            db.execute(
                select(
                    StudentExamMark.id,
                    Subject.name.label("subject"),
                    Subject.code.label("code"),
                    ExaminationSchedule.max_marks.label("max_score"),
                    StudentExamMark.marks_obtained.label("obtained_score"),
                    func.coalesce(StudentExamMark.grade, "N/A").label("grade"),
                    case(
                        (StudentExamMark.is_absent.is_(True), "Absent"),
                        (StudentExamMark.is_passed.is_(True), "Pass"),
                        else_="Fail",
                    ).label("status"),
                    (Examination.name + " (" + Examination.term + ")").label("term"),
                )
                .join(ExaminationSchedule, StudentExamMark.schedule_id == ExaminationSchedule.id)
                .join(Subject, ExaminationSchedule.subject_id == Subject.id)
                .join(Examination, ExaminationSchedule.examination_id == Examination.id)
                .where(StudentExamMark.student_id == student_id)
                .order_by(Subject.name.asc())
            )
            .mappings()
            .all()
        )

    @staticmethod
    def list_fee_installment_rows(db: Session, student_id: uuid.UUID) -> list[dict]:
        return list(
            db.execute(
                select(
                    FeeInstallment.id,
                    ("INV-" + func.substring(func.cast(FeeInstallment.id, String), 1, 8)).label("invoice_number"),
                    FeeInstallment.installment_name.label("description"),
                    FeeInstallment.amount,
                    FeeInstallment.due_date,
                    case(
                        (FeeInstallment.status == "paid", "Paid"),
                        else_="Pending",
                    ).label("status"),
                )
                .join(StudentFeeAssignment, FeeInstallment.assignment_id == StudentFeeAssignment.id)
                .where(StudentFeeAssignment.student_id == student_id)
                .order_by(FeeInstallment.due_date.asc())
            )
            .mappings()
            .all()
        )

    @staticmethod
    def list_section_assignments(db: Session, section_id: uuid.UUID) -> list[TeacherAssignment]:
        return list(
            db.execute(
                select(TeacherAssignment).where(
                    TeacherAssignment.section_id == section_id,
                    TeacherAssignment.is_active.is_(True),
                )
            )
            .scalars()
            .all()
        )
