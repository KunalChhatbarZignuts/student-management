"""Database persistence operations for Students and Admissions."""

import uuid

from sqlalchemy import String, case, func, select
from sqlalchemy.orm import Session

from app.modules.academics.classroom_models import Subject
from app.modules.academics.structure_models import AcademicYear, Grade, Section, StudentEnrollment
from app.modules.attendance.models import AttendanceRecord
from app.modules.examinations.models import Examination, ExaminationSchedule, StudentExamMark
from app.modules.fees.models import FeeInstallment, StudentFeeAssignment
from app.modules.parents.models import ParentStudentLink
from app.modules.students.models import Student


class StudentRepository:
    """Repository encapsulating Student queries and cross-module read projections."""

    @staticmethod
    def get_by_id(db: Session, student_id: uuid.UUID) -> Student | None:
        return db.get(Student, student_id)

    @staticmethod
    def get_by_user_id(db: Session, user_id: uuid.UUID) -> Student | None:
        return db.execute(select(Student).where(Student.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def list_paginated(
        db: Session,
        *,
        status: str | None = None,
        search: str | None = None,
        grade_id: uuid.UUID | None = None,
        section_id: uuid.UUID | None = None,
        skip: int = 0,
        limit: int = 20,
    ) -> tuple[list[Student], int]:
        query = select(Student)
        if status:
            query = query.where(Student.status == status.lower())
        if grade_id:
            query = query.where(Student.current_grade_id == grade_id)
        if section_id:
            query = query.where(Student.current_section_id == section_id)
        if search:
            s = f"%{search.strip().lower()}%"
            query = query.where(
                (Student.first_name.ilike(s))
                | (Student.last_name.ilike(s))
                | (func.concat(Student.first_name, " ", Student.last_name).ilike(s))
                | (Student.student_code.ilike(s))
                | (Student.enrollment_number.ilike(s))
            )

        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        students = list(
            db.execute(query.order_by(Student.created_at.desc()).offset(skip).limit(limit))
            .scalars()
            .all()
        )
        return students, total

    @staticmethod
    def get_active_enrollment_context(db: Session, student: Student) -> tuple[str | None, str | None, str | None, str | None]:
        """Resolve (academic_year, grade_name, section_name, class_teacher_name) for active enrollment."""
        active_enrollment = (
            db.execute(
                select(StudentEnrollment)
                .where(
                    StudentEnrollment.student_id == student.id,
                    StudentEnrollment.status == "ACTIVE",
                )
                .order_by(StudentEnrollment.created_at.desc())
            )
            .scalars()
            .first()
        )
        cur_year = None
        cur_grade = None
        cur_sec = None
        teacher_name = None
        if active_enrollment:
            if active_enrollment.academic_year_id:
                y = db.get(AcademicYear, active_enrollment.academic_year_id)
                cur_year = y.name if y else None
            if active_enrollment.grade_id:
                g = db.get(Grade, active_enrollment.grade_id)
                cur_grade = g.name if g else None
            if active_enrollment.section_id:
                s = db.get(Section, active_enrollment.section_id)
                if s:
                    cur_sec = s.name
                    if s.teacher_assignments:
                        for ta in s.teacher_assignments:
                            if getattr(ta, "role", "") == "class_teacher" and ta.teacher:
                                teacher_name = f"{ta.teacher.first_name} {ta.teacher.last_name}"
                                break
        return cur_year, cur_grade, cur_sec, teacher_name

    @staticmethod
    def get_max_roll_no(db: Session, section_id: uuid.UUID) -> int:
        max_roll = db.execute(
            select(func.max(StudentEnrollment.roll_no)).where(
                StudentEnrollment.section_id == section_id,
                StudentEnrollment.status == "ACTIVE",
            )
        ).scalar_one()
        return max_roll or 0

    @staticmethod
    def get_latest_enrollment(db: Session, student_id: uuid.UUID, *, active_only: bool = False) -> StudentEnrollment | None:
        stmt = select(StudentEnrollment).where(StudentEnrollment.student_id == student_id)
        if active_only:
            stmt = stmt.where(StudentEnrollment.status == "ACTIVE")
        return db.execute(stmt.order_by(StudentEnrollment.created_at.desc())).scalars().first()

    @staticmethod
    def list_active_enrollments(db: Session, student_id: uuid.UUID) -> list[StudentEnrollment]:
        return list(
            db.execute(
                select(StudentEnrollment).where(
                    StudentEnrollment.student_id == student_id,
                    StudentEnrollment.status == "ACTIVE",
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    def list_active_parent_links(db: Session, student_id: uuid.UUID) -> list[ParentStudentLink]:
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
