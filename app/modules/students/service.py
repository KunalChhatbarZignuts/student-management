import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.core.constants import UserRole, UserStatus
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.security import generate_secure_token, hash_password, hash_token
from app.integrations.email import send_invite_email
from app.modules.academics.schemas import (
    AttendanceRecordRead,
    AttendanceSummaryResponse,
    FeeInvoiceRead,
    StudentMarkRead,
)
from app.modules.academics.structure_models import (
    AcademicYear,
    Grade,
    Period,
    Section,
    StudentEnrollment,
    TeacherSubject,
    Timetable,
    TimetableEntry,
)
from app.modules.audit.id_generator import generate_enrollment_number, generate_student_code
from app.modules.audit.service import log_action
from app.modules.auth import service as auth_service
from app.modules.students.admission_models import Admission
from app.modules.attendance.models import AttendanceRecord
from app.modules.academics.classroom_models import Subject, TeacherAssignment
from app.modules.fees.models import FeePayment, StudentFeeAssignment
from app.modules.attendance.leave_models import StudentLeaveApplication
from app.modules.parents.models import Parent, ParentStudentLink
from app.modules.students.models import Student
from app.modules.students.repository import StudentRepository
from app.modules.students.schemas import (
    PaginatedStudentsResponse,
    StudentCreate,
    StudentCreateResponse,
    StudentDeleteResponse,
    StudentDetailResponse,
    StudentResponse,
    StudentUpdatePayload,
)
from app.modules.teachers.models import Teacher
from app.modules.users import service as users_service
from app.modules.users.models import User
from app.shared.validators import format_day_of_week
from app.modules.students.detail_schemas import (
    ComprehensiveStudentDetailResponse,
    StudentAcademicDetails,
    StudentAdmissionDetails,
    StudentAttendanceSummary,
    StudentDailyAttendanceItem,
    StudentEnrollmentHistoryItem,
    StudentFeeAdjustmentItem,
    StudentFeeInstallmentItem,
    StudentFeeSummary,
    StudentLeaveApplicationItem,
    StudentParentItem,
    StudentPaymentTransactionItem,
    StudentPersonalDetails,
    StudentSubjectItem,
    StudentTimetableSlotItem,
)


def get_student_comprehensive_details(
    student_id: uuid.UUID, db: Session
) -> ComprehensiveStudentDetailResponse:
    """Aggregates all personal, academic, admission, parent, attendance, leave, fee,

    and timetable records for a student into a single unified response.
    """
    # 1. Fetch Student and linked User
    student = StudentRepository.get_by_id(db, student_id)
    if not student:
        raise NotFoundError(f"Student with ID '{student_id}' not found")

    user = db.get(User, student.user_id) if student.user_id else None

    # 2. Build Personal Details
    personal_details = StudentPersonalDetails(
        first_name=student.first_name,
        middle_name=student.middle_name,
        last_name=student.last_name,
        dob=student.dob,
        gender=student.gender,
        blood_group=student.blood_group,
        allergies=student.allergies,
        medical_conditions=student.medical_conditions,
        emergency_contact_name=student.emergency_contact_name,
        emergency_contact_phone=student.emergency_contact_phone,
        authorized_pickup_info=student.authorized_pickup_info,
        phone=student.phone,
        alternate_phone=student.alternate_phone,
        email=user.email if user else None,
        address=student.address,
        city=student.city,
        state=student.state,
        country=student.country,
        postal_code=student.postal_code,
        profile_photo=student.profile_photo,
        department=student.department,
        status=student.status,
        admission_date=student.admission_date,
        created_at=student.created_at,
        user_id=student.user_id,
        user_status=user.status if user else None,
        must_change_password=user.must_change_password if user else False,
    )

    # 3. Academic Progression & Current Enrollment
    enrollments = (
        db.execute(
            select(StudentEnrollment)
            .options(
                joinedload(StudentEnrollment.grade),
                joinedload(StudentEnrollment.section),
                joinedload(StudentEnrollment.academic_year),
            )
            .where(StudentEnrollment.student_id == student_id)
            .order_by(StudentEnrollment.created_at.desc())
        )
        .scalars()
        .all()
    )

    enrollment_history: list[StudentEnrollmentHistoryItem] = []
    active_enrollment: StudentEnrollment | None = None

    for enr in enrollments:
        if not active_enrollment and enr.status.lower() in ("active", "enrolled"):
            active_enrollment = enr

        # Find Class Teacher for this section
        ct_stmt = (
            select(Teacher)
            .join(TeacherAssignment, TeacherAssignment.teacher_id == Teacher.id)
            .where(
                TeacherAssignment.section_id == enr.section_id,
                TeacherAssignment.is_active.is_(True),
            )
        )
        ct = db.execute(ct_stmt).scalars().first()
        ct_name = f"{ct.first_name} {ct.last_name}" if ct else None

        roll_str = str(enr.roll_no) if enr.roll_no is not None else None
        enrollment_history.append(
            StudentEnrollmentHistoryItem(
                id=enr.id,
                enrollment_number=student.enrollment_number,
                roll_number=roll_str,
                academic_year_name=enr.academic_year.name if enr.academic_year else "N/A",
                grade_name=enr.grade.name if enr.grade else student.class_name,
                section_name=enr.section.name if enr.section else student.section,
                status=enr.status,
                class_teacher_name=ct_name,
                enrolled_at=enr.created_at,
            )
        )

    is_currently_enrolled = active_enrollment is not None
    current_enrollment_status = active_enrollment.status if active_enrollment else (enrollments[0].status if enrollments else "UNENROLLED")

    # Fallback to the latest enrollment if no active one found
    if not active_enrollment and enrollments:
        active_enrollment = enrollments[0]

    current_year_name = active_enrollment.academic_year.name if active_enrollment and active_enrollment.academic_year else None
    current_grade_name = active_enrollment.grade.name if active_enrollment and active_enrollment.grade else student.class_name
    current_section_name = active_enrollment.section.name if active_enrollment and active_enrollment.section else student.section
    current_roll = str(active_enrollment.roll_no) if active_enrollment and active_enrollment.roll_no is not None else None
    current_enr_num = student.enrollment_number

    # Current Section Class Teacher
    current_ct_name = None
    if active_enrollment and active_enrollment.section_id:
        ct_stmt = (
            select(Teacher)
            .join(TeacherAssignment, TeacherAssignment.teacher_id == Teacher.id)
            .where(
                TeacherAssignment.section_id == active_enrollment.section_id,
                TeacherAssignment.is_active.is_(True),
            )
        )
        ct = db.execute(ct_stmt).scalars().first()
        if ct:
            current_ct_name = f"{ct.first_name} {ct.last_name}"

    # Active Subjects for Current Section
    active_subjects: list[StudentSubjectItem] = []
    if active_enrollment and active_enrollment.section_id:
        ts_stmt = (
            select(TeacherSubject, Subject, Teacher)
            .join(Subject, TeacherSubject.subject_id == Subject.id)
            .outerjoin(Teacher, TeacherSubject.teacher_id == Teacher.id)
            .where(
                TeacherSubject.section_id == active_enrollment.section_id,
                TeacherSubject.status == "active",
            )
        )
        ts_rows = db.execute(ts_stmt).all()
        for ts, s, sub_teacher in ts_rows:
            teacher_display = f"{sub_teacher.first_name} {sub_teacher.last_name}" if sub_teacher else None
            active_subjects.append(
                StudentSubjectItem(
                    id=s.id,
                    name=s.name,
                    code=s.code,
                    department=s.department,
                    teacher_name=teacher_display,
                )
            )

    academic_details = StudentAcademicDetails(
        is_currently_enrolled=is_currently_enrolled,
        enrollment_status=current_enrollment_status,
        current_academic_year=current_year_name,
        current_grade=current_grade_name,
        current_section=current_section_name,
        grade_id=active_enrollment.grade_id if active_enrollment else student.current_grade_id,
        section_id=active_enrollment.section_id if active_enrollment else student.current_section_id,
        current_roll_number=current_roll,
        current_enrollment_number=current_enr_num,
        class_teacher_name=current_ct_name,
        active_subjects=active_subjects,
        enrollment_history=enrollment_history,
    )

    # 4. Parents & Guardians
    parents_query = (
        select(ParentStudentLink, Parent, User)
        .join(Parent, ParentStudentLink.parent_id == Parent.id)
        .outerjoin(User, Parent.user_id == User.id)
        .where(ParentStudentLink.student_id == student_id)
    )
    parent_results = db.execute(parents_query).all()

    parents_list: list[StudentParentItem] = []
    for link, parent, p_user in parent_results:
        parents_list.append(
            StudentParentItem(
                id=parent.id,
                first_name=parent.first_name,
                last_name=parent.last_name,
                relationship=link.relationship_type,
                phone=parent.phone,
                email=p_user.email if p_user else None,
                is_primary_contact=link.is_primary_guardian,
                is_emergency_contact=False,
                can_pickup=True,
                user_status=p_user.status if p_user else None,
            )
        )

    # If no linked Parent records exist, fallback to Student's direct guardian info
    if not parents_list and student.guardian_name:
        parts = student.guardian_name.strip().split(" ", 1)
        g_first = parts[0]
        g_last = parts[1] if len(parts) > 1 else ""
        parents_list.append(
            StudentParentItem(
                id=uuid.uuid4(),
                first_name=g_first,
                last_name=g_last,
                relationship="GUARDIAN",
                phone=student.guardian_phone or "N/A",
                email=student.guardian_email,
                is_primary_contact=True,
                is_emergency_contact=True,
                can_pickup=True,
                user_status=None,
            )
        )

    # 5. Admission Details
    adm_stmt = (
        select(Admission)
        .options(joinedload(Admission.academic_year))
        .where(Admission.student_id == student_id)
        .order_by(Admission.created_at.desc())
    )
    admission = db.execute(adm_stmt).scalars().first()

    admission_details = StudentAdmissionDetails(
        application_number=admission.admission_number if admission else None,
        status=admission.status if admission else student.status,
        admission_date=student.admission_date,
        submitted_at=admission.created_at if admission else None,
        reviewed_at=None,
        approved_at=None,
        academic_year_name=admission.academic_year.name if admission and admission.academic_year else current_year_name,
        previous_school_name=student.previous_school_name,
        previous_school_details=student.previous_school_details,
    )

    # 6. Attendance Analytics & History
    records = (
        db.execute(
            select(AttendanceRecord)
            .options(joinedload(AttendanceRecord.session))
            .where(AttendanceRecord.student_id == student_id)
            .order_by(AttendanceRecord.date.desc())
        )
        .scalars()
        .all()
    )

    total_days = len(records)
    present_days = sum(1 for r in records if r.status.upper() in ("PRESENT", "P"))
    absent_days = sum(1 for r in records if r.status.upper() in ("ABSENT", "A"))
    late_days = sum(1 for r in records if r.status.upper() in ("LATE", "L"))
    excused_days = sum(1 for r in records if r.status.upper() in ("EXCUSED", "HALF_DAY", "E"))

    rate = round(((present_days + late_days) / total_days * 100), 1) if total_days > 0 else 0.0

    recent_attendance: list[StudentDailyAttendanceItem] = []
    for r in records[:30]:
        sub_name = None
        tch_name = None
        slot_display = None
        if r.session:
            slot_display = f"Period {r.session.period}" if r.session.period else "Daily Session"
            if r.session.subject_id:
                sub = db.get(Subject, r.session.subject_id)
                sub_name = sub.name if sub else None
            if r.session.taken_by_teacher_id:
                tch = db.get(Teacher, r.session.taken_by_teacher_id)
                tch_name = f"{tch.first_name} {tch.last_name}" if tch else None

        recent_attendance.append(
            StudentDailyAttendanceItem(
                date=r.date,
                status=r.status.upper(),
                period_slot=slot_display,
                subject_name=sub_name,
                teacher_name=tch_name,
                remarks=r.remark or r.notes,
            )
        )

    attendance_summary = StudentAttendanceSummary(
        total_days=total_days,
        present_days=present_days,
        absent_days=absent_days,
        late_days=late_days,
        excused_days=excused_days,
        attendance_rate_percentage=rate,
        recent_history=recent_attendance,
    )

    # 7. Student Leave Applications
    leaves = (
        db.execute(
            select(StudentLeaveApplication)
            .where(StudentLeaveApplication.student_id == student_id)
            .order_by(StudentLeaveApplication.created_at.desc())
        )
        .scalars()
        .all()
    )

    leave_items: list[StudentLeaveApplicationItem] = []
    for lv in leaves:
        rev_name = None
        if lv.decided_by_teacher_id:
            rev_teacher = db.get(Teacher, lv.decided_by_teacher_id)
            if rev_teacher:
                rev_name = f"{rev_teacher.first_name} {rev_teacher.last_name}"

        leave_items.append(
            StudentLeaveApplicationItem(
                id=lv.id,
                start_date=lv.start_date,
                end_date=lv.end_date,
                days_count=lv.days_count,
                leave_type="Standard Leave",
                submission_role=lv.submission_role,
                reason=lv.reason,
                status=lv.status.upper(),
                reviewed_by_teacher_name=rev_name,
                reviewed_at=lv.decided_at,
                rejection_reason=lv.teacher_remarks,
                created_at=lv.created_at,
            )
        )

    # 8. Fees & Ledger Summary
    fee_assignment = (
        db.execute(
            select(StudentFeeAssignment)
            .options(
                joinedload(StudentFeeAssignment.fee_structure),
                joinedload(StudentFeeAssignment.academic_year),
                joinedload(StudentFeeAssignment.installments),
            )
            .where(StudentFeeAssignment.student_id == student_id)
            .order_by(StudentFeeAssignment.created_at.desc())
        )
        .scalars()
        .first()
    )

    fee_summary = StudentFeeSummary()
    if fee_assignment:
        # Calculate paid and outstanding
        paid_amt = sum(inst.paid_amount for inst in fee_assignment.installments)
        out_amt = sum(inst.outstanding_amount for inst in fee_assignment.installments)

        inst_items: list[StudentFeeInstallmentItem] = []
        for inst in sorted(fee_assignment.installments, key=lambda x: x.installment_number):
            inst_items.append(
                StudentFeeInstallmentItem(
                    id=inst.id,
                    installment_number=inst.installment_number,
                    installment_name=inst.installment_name,
                    due_date=inst.due_date,
                    amount=inst.amount,
                    paid_amount=inst.paid_amount,
                    balance=inst.outstanding_amount,
                    status=inst.status.upper(),
                )
            )

        # Payments
        payments = (
            db.execute(
                select(FeePayment)
                .where(FeePayment.assignment_id == fee_assignment.id)
                .order_by(FeePayment.payment_date.desc())
            )
            .scalars()
            .all()
        )

        payment_items: list[StudentPaymentTransactionItem] = [
            StudentPaymentTransactionItem(
                id=p.id,
                receipt_number=p.receipt_number,
                payment_method=p.payment_method,
                amount=p.amount,
                payment_date=p.payment_date,
                status=p.status.upper(),
                reference_note=p.reference_note,
            )
            for p in payments
        ]

        # Adjustments / Grade change fee entries
        adj_items: list[StudentFeeAdjustmentItem] = []
        if getattr(fee_assignment, "adjustments", None):
            for a in sorted(
                fee_assignment.adjustments,
                key=lambda x: (x.created_at or datetime.min, getattr(x, "id", "")),
                reverse=True,
            ):
                adj_items.append(
                    StudentFeeAdjustmentItem(
                        id=a.id,
                        adjustment_type=a.adjustment_type,
                        category=a.category,
                        description=a.description,
                        calculation_type=a.calculation_type,
                        amount=a.amount,
                        created_at=a.created_at,
                    )
                )

        overpaid_amt = max(Decimal("0.00"), paid_amt - (fee_assignment.final_payable_amount or Decimal("0.00")))

        fee_summary = StudentFeeSummary(
            has_fee_assignment=True,
            fee_structure_name=fee_assignment.fee_structure.name if fee_assignment.fee_structure else "Standard Fee Plan",
            academic_year_name=fee_assignment.academic_year.name if fee_assignment.academic_year else current_year_name,
            currency=fee_assignment.currency or "USD",
            total_amount=fee_assignment.base_amount + fee_assignment.total_additional,
            discount_amount=fee_assignment.total_discount,
            net_amount=fee_assignment.final_payable_amount,
            paid_amount=paid_amt,
            outstanding_balance=out_amt,
            overpaid_amount=overpaid_amt,
            status=fee_assignment.status.upper(),
            installments=inst_items,
            payments=payment_items,
            adjustments=adj_items,
        )

    # 9. Class Timetable
    timetable_slots: list[StudentTimetableSlotItem] = []
    if active_enrollment and active_enrollment.section_id:
        tt = (
            db.execute(
                select(Timetable)
                .where(
                    Timetable.section_id == active_enrollment.section_id,
                    Timetable.status == "published",
                )
                .order_by(Timetable.version.desc())
            )
            .scalars()
            .first()
        )

        if tt:
            entries = (
                db.execute(
                    select(TimetableEntry, Period, Subject, Teacher)
                    .join(Period, TimetableEntry.period_id == Period.id)
                    .outerjoin(Subject, TimetableEntry.subject_id == Subject.id)
                    .outerjoin(Teacher, TimetableEntry.teacher_id == Teacher.id)
                    .where(TimetableEntry.timetable_id == tt.id)
                    .order_by(TimetableEntry.day_of_week, Period.number)
                )
                .all()
            )

            for entry, period, subject, teacher in entries:
                t_name = f"{teacher.first_name} {teacher.last_name}" if teacher else None
                timetable_slots.append(
                    StudentTimetableSlotItem(
                        day_of_week=format_day_of_week(entry.day_of_week),
                        period_name=period.name,
                        start_time=period.start_time.strftime("%H:%M") if hasattr(period.start_time, "strftime") else str(period.start_time),
                        end_time=period.end_time.strftime("%H:%M") if hasattr(period.end_time, "strftime") else str(period.end_time),
                        subject_name=subject.name if subject else "General Period",
                        subject_code=subject.code if subject else None,
                        teacher_name=t_name,
                        room_number=entry.room_number,
                    )
                )

    return ComprehensiveStudentDetailResponse(
        student_id=student.id,
        student_code=student.student_code,
        enrollment_number=current_enr_num,
        personal_details=personal_details,
        academic_details=academic_details,
        parents=parents_list,
        admission_details=admission_details,
        attendance_summary=attendance_summary,
        leave_applications=leave_items,
        fees=fee_summary,
        timetable=timetable_slots,
    )



# ==========================================
# Student Portal & Admin Service Workflows
# ==========================================

def get_student_for_user(db: Session, user_id: uuid.UUID) -> Student:
    student = StudentRepository.get_by_user_id(db, user_id)
    if not student:
        raise NotFoundError("Student profile record not found")
    return student


def get_student_portal_profile(db: Session, user: User) -> StudentDetailResponse:
    student = get_student_for_user(db, user.id)
    cur_year, cur_grade, cur_sec, teacher_name = StudentRepository.get_active_enrollment_context(db, student)
    return StudentDetailResponse(
        id=student.id,
        student_code=student.student_code,
        enrollment_number=student.enrollment_number,
        user_id=student.user_id,
        first_name=student.first_name,
        last_name=student.last_name,
        dob=student.dob,
        class_name=student.class_name,
        section=student.section,
        department=student.department,
        admission_date=student.admission_date,
        guardian_name=student.guardian_name,
        guardian_phone=student.guardian_phone,
        guardian_email=student.guardian_email,
        status=student.status,
        current_grade_id=student.current_grade_id,
        current_section_id=student.current_section_id,
        blood_group=student.blood_group,
        allergies=student.allergies,
        medical_conditions=student.medical_conditions,
        emergency_contact_name=student.emergency_contact_name,
        emergency_contact_phone=student.emergency_contact_phone,
        authorized_pickup_info=student.authorized_pickup_info,
        created_at=student.created_at,
        email=user.email,
        user_status=user.status,
        current_academic_year=cur_year,
        current_grade=cur_grade or student.class_name,
        current_section=cur_sec or student.section,
        class_teacher_name=teacher_name,
    )


def get_student_attendance_summary(db: Session, student_id: uuid.UUID) -> AttendanceSummaryResponse:
    records = StudentRepository.list_attendance_records(db, student_id)
    records_list = []
    attended = 0
    excused = 0
    for r in records:
        rec_data = AttendanceRecordRead.model_validate(r)
        if rec_data.date is None and r.session_id and r.session:
            rec_data.date = r.session.date
        st_lower = r.status.lower()
        if st_lower in ("present", "excused", "late"):
            attended += 1
        if st_lower == "excused":
            excused += 1
        records_list.append(rec_data)

    total = len(records_list)
    pct = round((attended / total * 100), 1) if total > 0 else 100.0
    return AttendanceSummaryResponse(
        total_classes=total,
        attended_classes=attended,
        percentage=pct,
        excused_absences=excused,
        records=records_list,
    )


def get_student_marks(db: Session, student_id: uuid.UUID) -> list[StudentMarkRead]:
    rows = StudentRepository.list_exam_marks_rows(db, student_id)
    return [
        StudentMarkRead(
            id=r["id"],
            subject=r["subject"],
            code=r["code"],
            max_score=int(r["max_score"] or 100),
            obtained_score=int(r["obtained_score"] or 0),
            grade=r["grade"],
            status=r["status"],
            term=r["term"],
        )
        for r in rows
    ]


def get_student_fees(db: Session, student_id: uuid.UUID) -> list[FeeInvoiceRead]:
    rows = StudentRepository.list_fee_installment_rows(db, student_id)
    return [
        FeeInvoiceRead(
            id=r["id"],
            invoice_number=r["invoice_number"],
            description=r["description"],
            amount=float(r["amount"] or 0.0),
            due_date=r["due_date"],
            status=r["status"],
        )
        for r in rows
    ]


def create_student(
    db: Session, *, payload: StudentCreate, actor_user_id: uuid.UUID, ip: str | None
) -> StudentCreateResponse:
    year = db.get(AcademicYear, payload.academic_year_id)
    if not year or year.status != "active":
        raise BadRequestError("Academic Year not found or inactive")

    grade = db.get(Grade, payload.grade_id)
    if not grade or grade.status != "active":
        raise BadRequestError("Grade not found or inactive")
    if grade.academic_year_id != year.id:
        raise BadRequestError(f"Grade '{grade.name}' does not belong to Academic Year '{year.name}'")

    section = db.get(Section, payload.section_id)
    if not section or section.status != "active":
        raise BadRequestError("Section not found or inactive")
    if section.grade_id != grade.id:
        raise BadRequestError(f"Section '{section.name}' does not belong to Grade '{grade.name}'")

    if users_service.get_user_by_email(db, payload.email):
        raise ConflictError("A user with this email already exists")

    adm_year = payload.admission_date.year
    department = payload.department or "General"
    student_code = generate_student_code(db, adm_year, department)
    enrollment_number = generate_enrollment_number(db, adm_year)

    initial_password = None
    if payload.password and payload.password.strip():
        initial_password = payload.password.strip()
        user_status = UserStatus.ACTIVE.value
        pwd_hash = hash_password(initial_password)
    else:
        user_status = UserStatus.INVITED.value
        pwd_hash = None

    user = User(
        email=payload.email.lower(),
        role=UserRole.STUDENT.value,
        status=user_status,
        password_hash=pwd_hash,
    )
    users_service.create_user_account(db, user, flush=True)

    student = Student(
        student_code=student_code,
        enrollment_number=enrollment_number,
        user_id=user.id,
        first_name=payload.first_name,
        last_name=payload.last_name,
        dob=payload.dob,
        class_name=grade.name,
        section=section.name,
        current_grade_id=grade.id,
        current_section_id=section.id,
        blood_group=payload.blood_group,
        allergies=payload.allergies,
        medical_conditions=payload.medical_conditions,
        emergency_contact_name=payload.emergency_contact_name,
        emergency_contact_phone=payload.emergency_contact_phone,
        authorized_pickup_info=payload.authorized_pickup_info,
        department=department,
        admission_date=payload.admission_date,
        guardian_name=payload.guardian_name,
        guardian_phone=payload.guardian_phone,
        guardian_email=payload.guardian_email,
        status="active",
    )
    db.add(student)
    db.flush()

    next_roll = StudentRepository.get_max_roll_no(db, section.id) + 1
    initial_enrollment = StudentEnrollment(
        student_id=student.id,
        grade_id=grade.id,
        section_id=section.id,
        academic_year_id=year.id,
        roll_no=next_roll,
        status="ACTIVE",
        enrollment_date=payload.admission_date,
        joined_on=payload.admission_date,
    )
    db.add(initial_enrollment)
    db.flush()

    raw_invite_token = ""
    invite_expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.INVITE_EXPIRE_HOURS)
    if user_status == UserStatus.INVITED.value:
        raw_invite_token = generate_secure_token()
        auth_service.create_user_invite(
            db,
            user_id=user.id,
            token_hash=hash_token(raw_invite_token),
            expires_at=invite_expires_at,
        )
        send_invite_email(user.email, raw_invite_token)

    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("students", "users", "academics")

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="user_created",
        entity_type="student",
        entity_id=str(student.id),
        metadata={
            "student_code": student_code,
            "enrollment_number": enrollment_number,
            "email": user.email,
            "grade_id": str(grade.id),
            "section_id": str(section.id),
        },
        ip=ip,
    )

    st_resp = StudentResponse.model_validate(student)
    st_resp.initial_password = initial_password
    st_resp.login_identifier = enrollment_number
    return StudentCreateResponse(
        student=st_resp,
        enrollment_number=enrollment_number,
        user_status=user.status,
        invite_expires_at=invite_expires_at,
        invite_token=raw_invite_token,
        initial_password=initial_password,
        login_identifier=enrollment_number,
    )


def list_students(
    db: Session,
    *,
    search: str | None = None,
    status_filter: str | None = None,
    grade_id: uuid.UUID | None = None,
    section_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 20,
) -> PaginatedStudentsResponse:
    from app.core.cache import cache_service

    cache_key = cache_service.build_key(
        search=search,
        status=status_filter,
        grade_id=grade_id,
        section_id=section_id,
        skip=skip,
        limit=limit,
    )

    def _load() -> PaginatedStudentsResponse:
        students, total = StudentRepository.list_paginated(
            db,
            status=status_filter,
            search=search,
            grade_id=grade_id,
            section_id=section_id,
            skip=skip,
            limit=limit,
        )
        return PaginatedStudentsResponse(
            items=[StudentResponse.model_validate(st) for st in students],
            total=total,
            skip=skip,
            limit=limit,
        )

    return cache_service.get_or_set_model(
        "students",
        cache_key,
        _load,
        model_type=PaginatedStudentsResponse,
        ttl=30,
    )


def get_student(db: Session, student_id: uuid.UUID) -> StudentResponse:
    student = StudentRepository.get_by_id(db, student_id)
    if not student:
        raise NotFoundError("Student not found")
    return StudentResponse.model_validate(student)


def get_student_profile_admin(db: Session, student_id: uuid.UUID) -> StudentDetailResponse:
    student = StudentRepository.get_by_id(db, student_id)
    if not student:
        raise NotFoundError("Student not found")
    user = users_service.get_user_by_id(db, student.user_id)
    cur_year, cur_grade, cur_sec, teacher_name = StudentRepository.get_active_enrollment_context(db, student)
    return StudentDetailResponse(
        id=student.id,
        student_code=student.student_code,
        enrollment_number=student.enrollment_number,
        user_id=student.user_id,
        first_name=student.first_name,
        last_name=student.last_name,
        dob=student.dob,
        class_name=student.class_name,
        section=student.section,
        department=student.department,
        admission_date=student.admission_date,
        guardian_name=student.guardian_name,
        guardian_phone=student.guardian_phone,
        guardian_email=student.guardian_email,
        status=student.status,
        current_grade_id=student.current_grade_id,
        current_section_id=student.current_section_id,
        blood_group=student.blood_group,
        allergies=student.allergies,
        medical_conditions=student.medical_conditions,
        emergency_contact_name=student.emergency_contact_name,
        emergency_contact_phone=student.emergency_contact_phone,
        authorized_pickup_info=student.authorized_pickup_info,
        created_at=student.created_at,
        email=user.email if user else None,
        user_status=user.status if user else None,
        current_academic_year=cur_year,
        current_grade=cur_grade or student.class_name,
        current_section=cur_sec or student.section,
        class_teacher_name=teacher_name,
    )


def update_student(
    db: Session,
    *,
    student_id: uuid.UUID,
    payload: StudentUpdatePayload,
    actor_user_id: uuid.UUID,
    ip: str | None,
) -> StudentDetailResponse:
    student = StudentRepository.get_by_id(db, student_id)
    if not student:
        raise NotFoundError("Student not found")

    str_trim = lambda v: v.strip() or None  # noqa: E731
    if payload.first_name is not None:
        student.first_name = payload.first_name.strip()
    if payload.middle_name is not None:
        student.middle_name = str_trim(payload.middle_name)
    if payload.last_name is not None:
        student.last_name = payload.last_name.strip()
    if payload.dob is not None:
        student.dob = payload.dob
    if payload.gender is not None:
        student.gender = payload.gender
    if payload.phone is not None:
        student.phone = str_trim(payload.phone)
    if payload.alternate_phone is not None:
        student.alternate_phone = str_trim(payload.alternate_phone)
    if payload.department is not None:
        student.department = payload.department.strip()
    if payload.address is not None:
        student.address = str_trim(payload.address)
    if payload.city is not None:
        student.city = str_trim(payload.city)
    if payload.state is not None:
        student.state = str_trim(payload.state)
    if payload.country is not None:
        student.country = str_trim(payload.country)
    if payload.postal_code is not None:
        student.postal_code = str_trim(payload.postal_code)
    if payload.previous_school_name is not None:
        student.previous_school_name = str_trim(payload.previous_school_name)
    if payload.previous_school_details is not None:
        student.previous_school_details = str_trim(payload.previous_school_details)
    if payload.admission_date is not None:
        student.admission_date = payload.admission_date
    if payload.guardian_name is not None:
        student.guardian_name = str_trim(payload.guardian_name)
    if payload.guardian_phone is not None:
        student.guardian_phone = str_trim(payload.guardian_phone)
    if payload.guardian_email is not None:
        student.guardian_email = payload.guardian_email
    if payload.status is not None:
        student.status = payload.status
    if payload.blood_group is not None:
        student.blood_group = str_trim(payload.blood_group)
    if payload.allergies is not None:
        student.allergies = str_trim(payload.allergies)
    if payload.medical_conditions is not None:
        student.medical_conditions = str_trim(payload.medical_conditions)
    if payload.emergency_contact_name is not None:
        student.emergency_contact_name = str_trim(payload.emergency_contact_name)
    if payload.emergency_contact_phone is not None:
        student.emergency_contact_phone = str_trim(payload.emergency_contact_phone)
    if payload.authorized_pickup_info is not None:
        student.authorized_pickup_info = str_trim(payload.authorized_pickup_info)

    def _resolve_ay_id(preferred: uuid.UUID | None) -> uuid.UUID | None:
        if preferred:
            return preferred
        active_ay = (
            db.execute(select(AcademicYear).where(AcademicYear.status == "active").order_by(AcademicYear.is_current.desc()))
            .scalars()
            .first()
        )
        return active_ay.id if active_ay else None

    if payload.target_section_id:
        target_sec = db.get(Section, payload.target_section_id)
        if not target_sec:
            raise NotFoundError("Target section not found")
        target_gr = db.get(Grade, target_sec.grade_id)
        if not target_gr:
            raise NotFoundError("Target grade not found")

        target_ay_id = _resolve_ay_id(payload.target_academic_year_id or target_gr.academic_year_id)
        if not target_ay_id:
            raise BadRequestError("Academic year required for section enrollment")

        existing_enrollment = StudentRepository.get_latest_enrollment(db, student.id)
        if existing_enrollment:
            existing_enrollment.section_id = target_sec.id
            existing_enrollment.grade_id = target_gr.id
            existing_enrollment.academic_year_id = target_ay_id
            existing_enrollment.status = "ACTIVE"
            existing_enrollment.left_on = None
            existing_enrollment.reason = None
        else:
            db.add(
                StudentEnrollment(
                    student_id=student.id,
                    grade_id=target_gr.id,
                    section_id=target_sec.id,
                    academic_year_id=target_ay_id,
                    roll_no=1,
                    status="ACTIVE",
                    enrollment_date=student.admission_date or date.today(),
                    joined_on=student.admission_date or date.today(),
                )
            )

        student.current_grade_id = target_gr.id
        student.current_section_id = target_sec.id
        student.class_name = target_gr.name
        student.section = target_sec.name

        from app.modules.fees.service import sync_student_fee_to_grade

        sync_student_fee_to_grade(
            student_id=student.id,
            new_grade_id=target_gr.id,
            academic_year_id=target_ay_id,
            actor_user_id=actor_user_id,
            db=db,
        )
    elif payload.target_grade_id and payload.target_grade_id != student.current_grade_id:
        target_gr = db.get(Grade, payload.target_grade_id)
        if target_gr:
            student.current_grade_id = target_gr.id
            student.class_name = target_gr.name
            target_ay_id = _resolve_ay_id(payload.target_academic_year_id or target_gr.academic_year_id)
            existing_enrollment = StudentRepository.get_latest_enrollment(db, student.id)
            if existing_enrollment:
                existing_enrollment.grade_id = target_gr.id
                if target_ay_id:
                    existing_enrollment.academic_year_id = target_ay_id
            if target_ay_id:
                from app.modules.fees.service import sync_student_fee_to_grade

                sync_student_fee_to_grade(
                    student_id=student.id,
                    new_grade_id=target_gr.id,
                    academic_year_id=target_ay_id,
                    actor_user_id=actor_user_id,
                    db=db,
                )

    db.commit()
    db.refresh(student)
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("students", "users", "academics")

    log_action(
        db,
        action="student_updated",
        entity_type="student",
        actor_user_id=actor_user_id,
        entity_id=str(student.id),
        metadata={"student_id": str(student.id)},
        ip=ip,
    )
    return get_student_profile_admin(db, student.id)


def transfer_or_assign_student(
    db: Session,
    *,
    student_id: uuid.UUID,
    payload,
    actor_user_id: uuid.UUID,
    ip: str | None,
):
    from app.modules.academics import enrollment_service
    from app.modules.academics.grade_section_schemas import StudentEnrollPayload
    from app.modules.fees.service import sync_student_fee_to_grade

    student = StudentRepository.get_by_id(db, student_id)
    if not student:
        raise NotFoundError("Student not found")

    active_enrollment = StudentRepository.get_latest_enrollment(db, student.id, active_only=True)
    if not active_enrollment:
        target_sec = db.get(Section, payload.target_section_id)
        if not target_sec:
            raise NotFoundError("Target section not found")
        target_gr = db.get(Grade, target_sec.grade_id)
        if not target_gr:
            raise NotFoundError("Target grade not found")

        target_ay_id = target_gr.academic_year_id
        if not target_ay_id:
            active_ay = (
                db.execute(select(AcademicYear).where(AcademicYear.status == "active").order_by(AcademicYear.is_current.desc()))
                .scalars()
                .first()
            )
            target_ay_id = active_ay.id if active_ay else None

        if not target_ay_id:
            raise BadRequestError("Academic year required for section enrollment")

        enroll_payload = StudentEnrollPayload(
            academic_year_id=target_ay_id,
            grade_id=target_gr.id,
            section_id=target_sec.id,
            roll_no=None,
            enrollment_date=payload.transfer_date,
        )
        res = enrollment_service.enroll_student(student_id, enroll_payload, actor_user_id, ip, db)
        sync_student_fee_to_grade(
            student_id=student_id,
            new_grade_id=target_gr.id,
            academic_year_id=target_ay_id,
            actor_user_id=actor_user_id,
            db=db,
        )
        return res

    res = enrollment_service.transfer_student(student_id, payload, actor_user_id, ip, db)
    if res and res.grade_id and res.academic_year_id:
        sync_student_fee_to_grade(
            student_id=student_id,
            new_grade_id=res.grade_id,
            academic_year_id=res.academic_year_id,
            actor_user_id=actor_user_id,
            db=db,
        )
    return res


def delete_student(
    db: Session, *, student_id: uuid.UUID, actor_user_id: uuid.UUID, ip: str | None
) -> StudentDeleteResponse:
    student = StudentRepository.get_by_id(db, student_id)
    if not student:
        raise NotFoundError("Student not found")

    student.status = "deleted"
    if student.user_id:
        user = users_service.get_user_by_id(db, student.user_id)
        if user:
            user.status = UserStatus.DEACTIVATED.value
            auth_service.revoke_all_user_tokens(db, user.id)

    for enr in StudentRepository.list_active_enrollments(db, student.id):
        enr.status = "INACTIVE"
    for link in StudentRepository.list_active_parent_links(db, student.id):
        link.status = "inactive"

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="student_deleted",
        entity_type="student",
        entity_id=str(student.id),
        ip=ip,
    )
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("students", "users", "academics")

    return StudentDeleteResponse(
        id=student.id,
        message=f"Student {student.first_name} {student.last_name} deleted successfully and portal access revoked",
        status="deleted",
    )
