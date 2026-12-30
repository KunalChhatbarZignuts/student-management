"""Read-only database context builder & safe Text-to-SQL helper for AI Assistant."""

from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.modules.academics.classroom_models import Subject, TeacherAssignment
from app.modules.academics.structure_models import Grade, Period, Section, Timetable, TimetableEntry
from app.modules.attendance.leave_models import StudentLeaveApplication
from app.modules.attendance.models import AttendanceRecord, AttendanceSession
from app.modules.examinations.models import Examination
from app.modules.fees.models import FeeInstallment, StudentFeeAssignment
from app.modules.students.models import Student
from app.modules.teachers.models import Teacher
from app.modules.users.models import User

logger = logging.getLogger(__name__)

_SECTION_PATTERN = re.compile(r"\b(?:sec[- ]?)?(\d{1,2})[- ]?([a-z])\b", re.IGNORECASE)
_FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|execute|call|do|pg_read|password_hash|token_hash|refresh_tokens|password_resets|invites)\b",
    re.IGNORECASE,
)
_STAFF_ROLES = {"super_admin", "admin", "teacher"}
_ADMIN_ROLES = {"super_admin", "admin"}

_SENSITIVE_TABLES = {"refresh_tokens", "password_resets", "invites", "alembic_version"}
_SENSITIVE_COLUMNS = {"password_hash", "token_hash"}
_cached_schema_summary: str | None = None


def _get_live_schema_summary(db: Session) -> str:
    """Introspect all non-sensitive PostgreSQL tables & columns dynamically (cached)."""
    global _cached_schema_summary
    if _cached_schema_summary is not None:
        return _cached_schema_summary

    rows = db.execute(
        text(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
            ORDER BY table_name, ordinal_position
            """
        )
    ).all()

    tables: dict[str, list[str]] = {}
    for table_name, col_name in rows:
        if table_name in _SENSITIVE_TABLES or col_name in _SENSITIVE_COLUMNS:
            continue
        tables.setdefault(table_name, []).append(col_name)

    lines = ["PostgreSQL public schema tables (read-only):"]
    for tname, cols in tables.items():
        lines.append(f"- {tname}({', '.join(cols)})")
    lines.append(
        "\nKey join tips:\n"
        "- Grade Coordinator: grades.coordinator_teacher_id = teachers.id\n"
        "- Section Class Teacher: teacher_assignments.section_id = sections.id AND teacher_assignments.teacher_id = teachers.id AND teacher_assignments.is_class_teacher = true AND LOWER(teacher_assignments.status) = 'active'\n"
        "- Student in Section: students.current_section_id = sections.id\n"
        "- Pending Fees: fee_installments.assignment_id = student_fee_assignments.id AND student_fee_assignments.student_id = students.id AND fee_installments.outstanding_amount > 0"
    )
    _cached_schema_summary = "\n".join(lines)
    return _cached_schema_summary


def _extract_section_token(message: str) -> str | None:
    """Extract normalized section label like '9-B' or '10-A' from a question."""
    match = _SECTION_PATTERN.search(message)
    if not match:
        return None
    grade_num, letter = match.group(1), match.group(2).upper()
    return f"{grade_num}-{letter}"


def _query_students_by_section(db: Session, section_label: str) -> str:
    """Query active students belonging to a section (e.g. '9-B' / 'SEC-9-B')."""
    grade_num, letter = section_label.split("-", 1)
    code_candidates = [f"SEC-{grade_num}-{letter}", f"SEC-{grade_num}{letter}"]
    name_candidates = [f"{grade_num}-{letter}", f"{grade_num}{letter}"]

    section = (
        db.execute(
            select(Section).where(
                or_(
                    func.upper(Section.code).in_([c.upper() for c in code_candidates]),
                    func.upper(Section.name).in_([n.upper() for n in name_candidates]),
                )
            )
        )
        .scalars()
        .first()
    )

    stmt = (
        select(Student, User.email)
        .outerjoin(User, Student.user_id == User.id)
        .where(func.lower(Student.status) == "active")
    )
    if section is not None:
        stmt = stmt.where(Student.current_section_id == section.id)
    else:
        stmt = stmt.where(func.upper(Student.section) == section_label.upper())

    rows = db.execute(stmt.order_by(Student.first_name, Student.last_name)).all()
    if not rows:
        return f"No active students found in section {section_label}."

    lines = [f"Active students in section {section_label} ({len(rows)} total):"]
    for idx, (stu, email) in enumerate(rows, start=1):
        full_name = f"{stu.first_name} {stu.last_name}".strip()
        email_part = f" | {email}" if email else ""
        lines.append(f"{idx}. {full_name} ({stu.student_code}){email_part}")
    return "\n".join(lines)


def _query_students_with_pending_fees(db: Session, limit: int = 25) -> str:
    """Return students with outstanding fee balances from fee_installments."""
    pending_subq = (
        select(
            Student.id.label("student_id"),
            Student.first_name,
            Student.last_name,
            Student.student_code,
            func.sum(FeeInstallment.outstanding_amount).label("pending_amount"),
        )
        .join(StudentFeeAssignment, StudentFeeAssignment.student_id == Student.id)
        .join(FeeInstallment, FeeInstallment.assignment_id == StudentFeeAssignment.id)
        .where(FeeInstallment.outstanding_amount > 0)
        .group_by(Student.id, Student.first_name, Student.last_name, Student.student_code)
        .order_by(func.sum(FeeInstallment.outstanding_amount).desc())
    )
    all_rows = db.execute(pending_subq).all()
    if not all_rows:
        return "No students currently have pending fee dues."

    total_pending = sum(float(r.pending_amount or 0) for r in all_rows)
    lines = [
        f"Students with pending fees ({len(all_rows)} students, total outstanding: {total_pending:,.2f}):"
    ]
    for idx, r in enumerate(all_rows[:limit], start=1):
        name = f"{r.first_name} {r.last_name}".strip()
        lines.append(f"{idx}. {name} ({r.student_code}) — Pending: {float(r.pending_amount):,.2f}")
    if len(all_rows) > limit:
        lines.append(f"...and {len(all_rows) - limit} more students.")
    return "\n".join(lines)


def _query_teachers(db: Session, limit: int = 25) -> str:
    rows = db.execute(
        select(Teacher, User.email)
        .outerjoin(User, Teacher.user_id == User.id)
        .order_by(Teacher.first_name, Teacher.last_name)
    ).all()
    if not rows:
        return "No teachers found."
    lines = [f"Teachers & Faculty ({len(rows)} total):"]
    for idx, (t, email) in enumerate(rows[:limit], start=1):
        name = f"{t.first_name} {t.last_name}".strip()
        email_part = f" | {email}" if email else ""
        lines.append(f"{idx}. {name} ({t.employee_code}){email_part}")
    if len(rows) > limit:
        lines.append(f"...and {len(rows) - limit} more teachers.")
    return "\n".join(lines)


def _query_absent_students(db: Session, limit: int = 25) -> str:
    latest_date = db.execute(select(func.max(AttendanceRecord.date))).scalar_one_or_none()
    if not latest_date:
        return "No attendance records found in the database."

    rows = db.execute(
        select(Student.first_name, Student.last_name, Student.student_code, AttendanceSession.period)
        .join(AttendanceRecord, AttendanceRecord.student_id == Student.id)
        .outerjoin(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
        .where(
            AttendanceRecord.date == latest_date,
            func.upper(AttendanceRecord.status) == "ABSENT",
        )
        .order_by(Student.first_name, Student.last_name)
    ).all()
    if not rows:
        return f"No students marked ABSENT on {latest_date} (latest recorded date)."

    lines = [f"Absent students on {latest_date} ({len(rows)} records):"]
    for idx, (fn, ln, code, period) in enumerate(rows[:limit], start=1):
        period_part = f" | Period {period}" if period is not None else ""
        lines.append(f"{idx}. {fn} {ln} ({code}){period_part}")
    if len(rows) > limit:
        lines.append(f"...and {len(rows) - limit} more records.")
    return "\n".join(lines)


def _query_pending_leaves(db: Session, limit: int = 25) -> str:
    rows = db.execute(
        select(Student.first_name, Student.last_name, Student.student_code, StudentLeaveApplication.start_date, StudentLeaveApplication.end_date, StudentLeaveApplication.status)
        .join(StudentLeaveApplication, StudentLeaveApplication.student_id == Student.id)
        .where(func.lower(StudentLeaveApplication.status) == "pending")
        .order_by(StudentLeaveApplication.start_date.desc())
    ).all()
    if not rows:
        return "No pending leave applications found."
    lines = [f"Pending leave applications ({len(rows)} total):"]
    for idx, (fn, ln, code, sd, ed, st) in enumerate(rows[:limit], start=1):
        lines.append(f"{idx}. {fn} {ln} ({code}) | {sd} to {ed} | {st}")
    return "\n".join(lines)


def _query_examinations(db: Session, limit: int = 20) -> str:
    rows = db.execute(
        select(Examination).order_by(Examination.created_at.desc()).limit(limit)
    ).scalars().all()
    if not rows:
        return "No examinations found."
    lines = [f"Examinations ({len(rows)} shown):"]
    for idx, exam in enumerate(rows, start=1):
        lines.append(f"{idx}. {exam.name} | Status: {exam.status}")
    return "\n".join(lines)


def _query_school_overview(db: Session) -> str:
    """Return live aggregate counts for students, teachers, grades, and sections."""
    active_students = db.execute(
        select(func.count(Student.id)).where(func.lower(Student.status) == "active")
    ).scalar_one()
    total_teachers = db.execute(select(func.count(Teacher.id))).scalar_one()
    total_grades = db.execute(select(func.count(Grade.id))).scalar_one()
    total_sections = db.execute(select(func.count(Section.id))).scalar_one()
    return (
        f"Live School Database Summary:\n"
        f"- Active Students: {active_students}\n"
        f"- Teachers: {total_teachers}\n"
        f"- Grades: {total_grades}\n"
        f"- Sections: {total_sections}"
    )


def run_safe_readonly_sql(db: Session, sql: str, max_rows: int = 25) -> tuple[str | None, str | None]:
    """Execute a strictly validated single read-only SELECT query. Returns (result_text, error_text)."""
    cleaned = sql.strip()
    # Strip markdown code fences if the LLM wrapped the SQL
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:sql)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.rstrip(";").strip()

    if ";" in cleaned or not cleaned.lower().startswith("select"):
        return None, "Only a single SELECT statement is allowed."
    if _FORBIDDEN_SQL_PATTERN.search(cleaned):
        return None, "Query references a forbidden keyword or sensitive table/column."
    if not re.search(r"\blimit\s+\d+\b", cleaned, re.IGNORECASE):
        cleaned = f"{cleaned} LIMIT {max_rows}"

    try:
        result = db.execute(text(cleaned))
        cols = list(result.keys())
        rows = result.fetchmany(max_rows)
        if not rows:
            return "Query returned 0 rows.", None
        lines = [" | ".join(cols)]
        for row in rows:
            lines.append(" | ".join(str(v) for v in row))
        return "\n".join(lines), None
    except Exception as exc:
        db.rollback()
        logger.warning("Read-only AI SQL failed: %s | SQL: %s", exc, cleaned)
        return None, str(exc)


def try_llm_text_to_sql(message: str, role: str, db: Session) -> str | None:
    """Ask the configured LLM to generate a safe SELECT query for arbitrary questions (with 1 retry)."""
    if role not in _ADMIN_ROLES:
        return None
    from app.modules.ai.llm_client import generate_completion, is_llm_configured

    if not is_llm_configured():
        return None

    schema_summary = _get_live_schema_summary(db)
    sql_prompt = (
        "Generate ONLY a single PostgreSQL SELECT query (no markdown, no explanation, no comments) to answer the question.\n"
        "Never query password_hash, token_hash, refresh_tokens, password_resets, or invites.\n"
        "Always add LIMIT 25.\n\n"
        f"{schema_summary}"
    )

    messages: list[dict[str, str]] = [{"role": "user", "content": message}]
    for _attempt in range(2):
        sql = generate_completion(
            messages=messages,
            system_prompt=sql_prompt,
            max_tokens=300,
            temperature=0.0,
        )
        if not sql:
            return None
        result_text, err = run_safe_readonly_sql(db, sql)
        if result_text is not None:
            return result_text
        if not err:
            return None
        # Feed the database error back so the LLM can fix its SQL on attempt 2
        messages.append({"role": "assistant", "content": sql})
        messages.append({
            "role": "user",
            "content": f"That SQL failed with: {err}. Fix it and return ONLY a single valid PostgreSQL SELECT query.",
        })
    return None


_SECTION_LETTER_PATTERN = re.compile(r"\b(?:sec(?:tion)?\s*[-:]?\s*)([a-z])\b", re.IGNORECASE)


def _normalize_query(message: str) -> str:
    """Fix common spelling variations so grade/timetable matching is resilient."""
    text_val = re.sub(r"\b(?:gread|grad|grd|std|class)\b", "grade", message, flags=re.IGNORECASE)
    text_val = re.sub(r"\bgrade\s*[-:]?\s*(\d{1,2})\b", r"Grade \1", text_val, flags=re.IGNORECASE)
    text_val = re.sub(r"\btime\s+table\b", "timetable", text_val, flags=re.IGNORECASE)
    return text_val


def _match_grade(db: Session, message: str) -> Grade | None:
    """Find a Grade whose name or code appears in the normalized message."""
    normalized = _normalize_query(message).upper()
    grades = db.execute(select(Grade)).scalars().all()
    for g in sorted(grades, key=lambda x: len(x.name or ""), reverse=True):
        candidates = [c.upper() for c in (g.name, g.code) if c]
        if any(re.search(rf"\b{re.escape(c)}\b", normalized) for c in candidates):
            return g
    return None


def _query_all_grade_coordinators(db: Session) -> str:
    """Return every grade with its assigned coordinator (or Not Assigned)."""
    grades = db.execute(select(Grade).order_by(Grade.level, Grade.name)).scalars().all()
    if not grades:
        return "No grades found."
    lines = ["Grade Coordinators (all grades):"]
    for g in grades:
        coord_name = "Not Assigned"
        if g.coordinator_teacher_id:
            coord = db.get(Teacher, g.coordinator_teacher_id)
            if coord:
                coord_name = f"{coord.first_name} {coord.last_name} ({coord.employee_code})"
        lines.append(f"- {g.name} ({g.code or ''}): {coord_name}")
    return "\n".join(lines)


def _query_students_by_grade(db: Session, grade: Grade) -> str:
    """Return active students belonging to a named grade (e.g. LKG, Grade 1)."""
    rows = db.execute(
        select(Student, User.email)
        .outerjoin(User, Student.user_id == User.id)
        .where(
            func.lower(Student.status) == "active",
            Student.current_grade_id == grade.id,
        )
        .order_by(Student.first_name, Student.last_name)
    ).all()
    if not rows:
        return f"No active students found in {grade.name}."
    lines = [f"Active students in {grade.name} ({len(rows)} total):"]
    for idx, (stu, email) in enumerate(rows[:25], start=1):
        email_part = f" | {email}" if email else ""
        lines.append(f"{idx}. {stu.first_name} {stu.last_name} ({stu.student_code}){email_part}")
    if len(rows) > 25:
        lines.append(f"...and {len(rows) - 25} more students.")
    return "\n".join(lines)


def _query_timetable(db: Session, message: str) -> str:
    """Return today's timetable entries for a matched grade/section."""
    grade = _match_grade(db, message)
    today_idx = dt.date.today().isoweekday()  # 1=Mon .. 7=Sun
    day_names = {1: "Monday", 2: "Tuesday", 3: "Wednesday", 4: "Thursday", 5: "Friday", 6: "Saturday", 7: "Sunday"}
    day_label = day_names.get(today_idx, f"Day {today_idx}")

    stmt = (
        select(TimetableEntry, Period, Subject, Teacher, Section, Grade)
        .join(Timetable, TimetableEntry.timetable_id == Timetable.id)
        .join(Period, TimetableEntry.period_id == Period.id)
        .join(Section, Timetable.section_id == Section.id)
        .join(Grade, Timetable.grade_id == Grade.id)
        .outerjoin(Subject, TimetableEntry.subject_id == Subject.id)
        .outerjoin(Teacher, TimetableEntry.teacher_id == Teacher.id)
        .where(TimetableEntry.day_of_week == today_idx)
    )
    if grade:
        stmt = stmt.where(Timetable.grade_id == grade.id)

    sec_match = _SECTION_LETTER_PATTERN.search(message)
    if sec_match:
        letter = sec_match.group(1).upper()
        stmt = stmt.where(
            or_(
                func.upper(Section.name) == letter,
                func.upper(Section.name).like(f"%-{letter}"),
            )
        )

    rows = db.execute(stmt.order_by(Grade.level, Section.name, Period.number)).all()
    if not rows:
        scope = grade.name if grade else "any grade"
        return f"No timetable entries found for {scope} on {day_label}."

    lines = [f"Timetable for {grade.name if grade else 'All Grades'} — {day_label} ({len(rows)} slots):"]
    for entry, period, subj, teacher, sec, gr in rows[:25]:
        subj_name = subj.name if subj else "Free/Break"
        t_name = f"{teacher.first_name} {teacher.last_name}" if teacher else "TBD"
        lines.append(f"- {gr.name} {sec.name} | Period {period.number}: {subj_name} ({t_name})")
    if len(rows) > 25:
        lines.append(f"...and {len(rows) - 25} more slots.")
    return "\n".join(lines)


def _query_grade_class_teachers(db: Session, message: str) -> str | None:
    """Match any grade name/code (e.g. LKG, UKG, Grade 10, 10) and return coordinator & section class teachers."""
    matched_grade = _match_grade(db, message)
    if not matched_grade:
        return None

    coordinator_name = "Not Assigned"
    if matched_grade.coordinator_teacher_id:
        coord = db.get(Teacher, matched_grade.coordinator_teacher_id)
        if coord:
            coordinator_name = f"{coord.first_name} {coord.last_name} ({coord.employee_code})"

    sec_match = _SECTION_LETTER_PATTERN.search(message)
    target_letter = sec_match.group(1).upper() if sec_match else None

    sections = (
        db.execute(select(Section).where(Section.grade_id == matched_grade.id).order_by(Section.name))
        .scalars()
        .all()
    )

    lines = [
        f"Grade: {matched_grade.name} ({matched_grade.code or ''})",
        f"Grade Coordinator: {coordinator_name}",
    ]
    if not sections:
        lines.append("No sections found for this grade.")
        return "\n".join(lines)

    filtered_sections = sections
    if target_letter:
        subset = [
            s
            for s in sections
            if s.name.upper() == target_letter
            or s.name.upper().endswith(f"-{target_letter}")
            or (s.code or "").upper().endswith(f"-{target_letter}")
        ]
        if subset:
            filtered_sections = subset

    for sec in filtered_sections:
        ta = (
            db.execute(
                select(TeacherAssignment, Teacher)
                .join(Teacher, TeacherAssignment.teacher_id == Teacher.id)
                .where(
                    TeacherAssignment.section_id == sec.id,
                    TeacherAssignment.is_class_teacher.is_(True),
                    func.lower(TeacherAssignment.status) == "active",
                )
            )
            .first()
        )
        if ta:
            _, t = ta
            teacher_label = f"{t.first_name} {t.last_name} ({t.employee_code})"
        else:
            teacher_label = "Not Assigned"
        lines.append(f"- Section {sec.name} ({sec.code or ''}) Class Teacher: {teacher_label}")

    return "\n".join(lines)


def build_live_db_context(
    message: str,
    role: str,
    db: Session,
) -> tuple[str, str | None]:
    """Return (db_context_for_llm, direct_answer_if_offline) scoped by user role."""
    normalized_msg = _normalize_query(message)
    msg_lower = normalized_msg.lower()
    parts: list[str] = []

    if role in _STAFF_ROLES:
        if "timetable" in msg_lower:
            parts.append(_query_timetable(db, normalized_msg))

        grade_teacher_ctx: str | None = None
        if any(k in msg_lower for k in ("teacher", "coordinator", "class teacher")):
            grade_teacher_ctx = _query_grade_class_teachers(db, normalized_msg)
            if grade_teacher_ctx:
                parts.append(grade_teacher_ctx)
            elif "coordinator" in msg_lower:
                parts.append(_query_all_grade_coordinators(db))

        section_label = _extract_section_token(normalized_msg)
        if section_label:
            parts.append(_query_students_by_section(db, section_label))
        elif "student" in msg_lower and not any(k in msg_lower for k in ("fee", "due", "pending", "absent", "leave", "how many", "count", "total")):
            matched_grade = _match_grade(db, normalized_msg)
            if matched_grade:
                parts.append(_query_students_by_grade(db, matched_grade))

        if role in _ADMIN_ROLES and any(k in msg_lower for k in ("fee", "due", "pending fee", "unpaid", "overdue", "tuition", "payment")):
            parts.append(_query_students_with_pending_fees(db))

        if any(k in msg_lower for k in ("absent", "attendance", "present")):
            parts.append(_query_absent_students(db))

        if "leave" in msg_lower:
            parts.append(_query_pending_leaves(db))

        if any(k in msg_lower for k in ("exam", "test schedule")):
            parts.append(_query_examinations(db))

        if (
            any(k in msg_lower for k in ("teacher", "faculty", "staff"))
            and not grade_teacher_ctx
            and "coordinator" not in msg_lower
            and "timetable" not in msg_lower
            and not any(k in msg_lower for k in ("how many", "count", "total"))
        ):
            parts.append(_query_teachers(db))

        if any(k in msg_lower for k in ("how many", "total", "count", "summary", "overview")):
            parts.append(_query_school_overview(db))

    if not parts and role in _ADMIN_ROLES:
        sql_result = try_llm_text_to_sql(message, role, db)
        if sql_result:
            parts.append(sql_result)

    combined = "\n\n".join(parts)
    return combined, (combined if combined else None)
