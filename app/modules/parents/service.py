"""Business logic and workflows for Parents, Guardian-Student linking, and Parent Portal."""

import datetime as dt
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.core.constants import UserRole, UserStatus
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.security import generate_secure_token, hash_password, hash_token
from app.integrations.email import send_invite_email
from app.modules.academics.schemas import (
    AttendanceRecordRead,
    AttendanceSummaryResponse,
    FeeInvoiceRead,
    StudentMarkRead,
)
from app.modules.academics.structure_models import AcademicYear, Grade, Section
from app.modules.audit.service import log_action
from app.modules.auth import service as auth_service
from app.modules.parents.models import Parent, ParentStudentLink
from app.modules.parents.repository import ParentRepository
from app.modules.parents.schemas import (
    LinkedChildDetail,
    LinkedParentDetail,
    PaginatedParentsResponse,
    ParentCreate,
    ParentDeleteResponse,
    ParentLinkResponse,
    ParentNotificationItem,
    ParentProfileUpdate,
    ParentResponse,
    ParentStatusUpdate,
    ParentUnlinkResponse,
    ParentUpdate,
    ParentWithChildrenResponse,
    UpdateRelationshipPayload,
)
from app.modules.students.models import Student
from app.modules.users import service as users_service
from app.modules.users.models import User


def build_linked_child_detail(db: Session, link: ParentStudentLink, student: Student) -> LinkedChildDetail:
    active_enr = ParentRepository.get_latest_active_enrollment(db, student.id)
    cur_year = None
    cur_grade = student.class_name
    cur_sec = student.section
    teacher_name = None

    if active_enr:
        if active_enr.academic_year_id:
            y = db.get(AcademicYear, active_enr.academic_year_id)
            if y:
                cur_year = y.name
        if active_enr.grade_id:
            g = db.get(Grade, active_enr.grade_id)
            if g:
                cur_grade = g.name
        if active_enr.section_id:
            s = db.get(Section, active_enr.section_id)
            if s:
                cur_sec = s.name
                if s.teacher_assignments:
                    for ta in s.teacher_assignments:
                        if getattr(ta, "role", "") == "class_teacher" and getattr(ta, "is_active", True) and ta.teacher:
                            teacher_name = f"{ta.teacher.first_name} {ta.teacher.last_name}"
                            break

    return LinkedChildDetail(
        id=student.id,
        relationship_id=link.id,
        student_id=student.id,
        student_code=student.student_code,
        enrollment_number=student.enrollment_number,
        first_name=student.first_name,
        last_name=student.last_name,
        dob=student.dob,
        class_name=cur_grade,
        section=cur_sec,
        department=student.department,
        academic_year=cur_year,
        class_teacher_name=teacher_name,
        relationship_type=link.relationship_type,
        is_primary_guardian=link.is_primary_guardian,
        verification_status=link.verification_status,
        status=link.status,
        linked_at=link.linked_at,
    )


def get_parent_profile_for_user(db: Session, user_id: uuid.UUID) -> Parent:
    parent = ParentRepository.get_by_user_id(db, user_id)
    if not parent:
        raise NotFoundError("Parent profile not found")
    return parent


def verify_parent_child_link(db: Session, parent_id: uuid.UUID, student_id: uuid.UUID) -> tuple[ParentStudentLink, Student]:
    link = ParentRepository.get_active_link(db, parent_id, student_id)
    if not link:
        raise ForbiddenError("Access denied: Student is not linked to your guardian account")
    student = db.get(Student, student_id)
    if not student or student.status == "deleted":
        raise NotFoundError("Student record not found")
    return link, student


def _build_parent_with_children(db: Session, parent: Parent, user: User | None) -> ParentWithChildrenResponse:
    links = ParentRepository.list_active_links_for_parent(db, parent.id)
    children: list[LinkedChildDetail] = []
    for link in links:
        s = db.get(Student, link.student_id)
        if s:
            children.append(build_linked_child_detail(db, link, s))

    return ParentWithChildrenResponse(
        id=parent.id,
        user_id=parent.user_id,
        email=user.email if user else "",
        first_name=parent.first_name,
        last_name=parent.last_name,
        phone=parent.phone,
        address=parent.address,
        profile_image=parent.profile_image,
        user_status=user.status if user else "invited",
        children_count=len(children),
        children=children,
        created_at=parent.created_at,
    )


def list_parents(
    db: Session, *, skip: int = 0, limit: int = 50, search: str | None = None, status_filter: str | None = None
) -> PaginatedParentsResponse:
    from app.core.cache import cache_service

    key = cache_service.build_key(skip=skip, limit=limit, search=search, status=status_filter)

    def _load() -> PaginatedParentsResponse:
        parents, total = ParentRepository.list_paginated(
            db, skip=skip, limit=limit, search=search, status=status_filter
        )
        items = [_build_parent_with_children(db, p, users_service.get_user_by_id(db, p.user_id)) for p in parents]
        return PaginatedParentsResponse(items=items, total=total, skip=skip, limit=limit)

    return cache_service.get_or_set_model(
        "parents",
        key,
        _load,
        model_type=PaginatedParentsResponse,
        ttl=30,
    )


def create_parent(
    db: Session, *, payload: ParentCreate, actor_user_id: uuid.UUID, ip: str | None
) -> ParentResponse:
    if users_service.get_user_by_email(db, payload.email):
        raise ConflictError("A user with this email already exists")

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
        role=UserRole.PARENT.value,
        status=user_status,
        password_hash=pwd_hash,
    )
    users_service.create_user_account(db, user, flush=True)

    parent = Parent(
        user_id=user.id,
        first_name=payload.first_name.strip(),
        last_name=payload.last_name.strip(),
        phone=payload.phone.strip() if payload.phone else None,
        address=payload.address.strip() if payload.address else None,
        profile_image=payload.profile_image,
    )
    db.add(parent)
    db.flush()

    if user_status == UserStatus.INVITED.value:
        raw_token = generate_secure_token()
        auth_service.create_user_invite(
            db,
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.INVITE_EXPIRE_HOURS),
        )
        send_invite_email(user.email, raw_token)

    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("parents", "users")
    db.refresh(parent)

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="parent_created",
        entity_type="parent",
        entity_id=str(parent.id),
        ip=ip,
    )

    return ParentResponse(
        id=parent.id,
        user_id=parent.user_id,
        email=user.email,
        first_name=parent.first_name,
        last_name=parent.last_name,
        phone=parent.phone,
        address=parent.address,
        profile_image=parent.profile_image,
        user_status=user.status,
        created_at=parent.created_at,
        updated_at=parent.updated_at,
        initial_password=initial_password,
        login_identifier=user.email,
    )


def get_available_students_for_linking(db: Session, search: str | None = None) -> list[dict]:
    students = ParentRepository.list_unlinked_students(db, search=search)
    items = []
    for st in students:
        class_name = st.class_name
        sec_name = st.section
        active_enr = ParentRepository.get_latest_active_enrollment(db, st.id)
        if active_enr:
            if active_enr.grade_id:
                g = db.get(Grade, active_enr.grade_id)
                if g:
                    class_name = g.name
            if active_enr.section_id:
                s = db.get(Section, active_enr.section_id)
                if s:
                    sec_name = s.name

        items.append(
            {
                "id": str(st.id),
                "student_code": st.student_code,
                "enrollment_number": st.enrollment_number or st.student_code,
                "first_name": st.first_name,
                "last_name": st.last_name,
                "class_name": class_name or "Class",
                "section": sec_name or "A",
                "label": f"{st.first_name} {st.last_name} ({st.enrollment_number or st.student_code}) - {class_name or 'Class'} ({sec_name or 'A'})",
            }
        )
    return items


def get_parent_detail(db: Session, parent_id: uuid.UUID) -> ParentWithChildrenResponse:
    parent = ParentRepository.get_by_id(db, parent_id)
    if not parent:
        raise NotFoundError("Parent record not found")
    return _build_parent_with_children(db, parent, users_service.get_user_by_id(db, parent.user_id))


def update_parent(
    db: Session, *, parent_id: uuid.UUID, payload: ParentUpdate, actor_user_id: uuid.UUID, ip: str | None
) -> ParentResponse:
    parent = ParentRepository.get_by_id(db, parent_id)
    if not parent:
        raise NotFoundError("Parent record not found")

    if payload.first_name is not None:
        parent.first_name = payload.first_name.strip()
    if payload.last_name is not None:
        parent.last_name = payload.last_name.strip()
    if payload.phone is not None:
        parent.phone = payload.phone.strip() if payload.phone else None
    if payload.address is not None:
        parent.address = payload.address.strip() if payload.address else None
    if payload.profile_image is not None:
        parent.profile_image = payload.profile_image

    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("parents", "users")
    db.refresh(parent)
    user = users_service.get_user_by_id(db, parent.user_id)

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="parent_updated",
        entity_type="parent",
        entity_id=str(parent.id),
        ip=ip,
    )

    return ParentResponse(
        id=parent.id,
        user_id=parent.user_id,
        email=user.email if user else None,
        first_name=parent.first_name,
        last_name=parent.last_name,
        phone=parent.phone,
        address=parent.address,
        profile_image=parent.profile_image,
        user_status=user.status if user else None,
        created_at=parent.created_at,
        updated_at=parent.updated_at,
    )


def update_parent_status(
    db: Session, *, parent_id: uuid.UUID, payload: ParentStatusUpdate, actor_user_id: uuid.UUID, ip: str | None
) -> ParentResponse:
    parent = ParentRepository.get_by_id(db, parent_id)
    if not parent:
        raise NotFoundError("Parent record not found")
    user = users_service.get_user_by_id(db, parent.user_id)
    if not user:
        raise NotFoundError("Parent user account not found")

    user.status = payload.status
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("parents", "users")
    db.refresh(user)

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="parent_status_updated",
        entity_type="user",
        entity_id=str(user.id),
        metadata={"new_status": payload.status},
        ip=ip,
    )

    return ParentResponse(
        id=parent.id,
        user_id=parent.user_id,
        email=user.email,
        first_name=parent.first_name,
        last_name=parent.last_name,
        phone=parent.phone,
        address=parent.address,
        profile_image=parent.profile_image,
        user_status=user.status,
        created_at=parent.created_at,
        updated_at=parent.updated_at,
    )


def delete_parent(
    db: Session, *, parent_id: uuid.UUID, actor_user_id: uuid.UUID, ip: str | None
) -> ParentDeleteResponse:
    parent = ParentRepository.get_by_id(db, parent_id)
    if not parent:
        raise NotFoundError("Parent record not found")

    if parent.user_id:
        user = users_service.get_user_by_id(db, parent.user_id)
        if user:
            user.status = UserStatus.DEACTIVATED.value
            auth_service.revoke_all_user_tokens(db, user.id)

    for link in ParentRepository.list_active_links_for_parent(db, parent.id):
        link.status = "inactive"

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="parent_deleted",
        entity_type="parent",
        entity_id=str(parent.id),
        ip=ip,
    )
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("parents", "users")

    return ParentDeleteResponse(
        id=parent.id,
        message=f"Parent {parent.first_name} {parent.last_name} deleted successfully and portal access revoked",
        status="deactivated",
    )


def resend_parent_invite(
    db: Session, *, parent_id: uuid.UUID, actor_user_id: uuid.UUID, ip: str | None
) -> dict[str, str]:
    parent = ParentRepository.get_by_id(db, parent_id)
    if not parent:
        raise NotFoundError("Parent record not found")
    user = users_service.get_user_by_id(db, parent.user_id)
    if not user:
        raise NotFoundError("User account not found")

    raw_token = generate_secure_token()
    auth_service.create_user_invite(
        db,
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.INVITE_EXPIRE_HOURS),
    )
    user.status = UserStatus.INVITED.value
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("parents", "users")

    send_invite_email(user.email, raw_token)
    log_action(
        db,
        actor_user_id=actor_user_id,
        action="parent_invite_resent",
        entity_type="parent",
        entity_id=str(parent.id),
        ip=ip,
    )
    return {"message": f"Invitation email successfully resent to {user.email}"}


def get_parent_children(db: Session, parent_id: uuid.UUID) -> list[LinkedChildDetail]:
    parent = ParentRepository.get_by_id(db, parent_id)
    if not parent:
        raise NotFoundError("Parent record not found")

    children: list[LinkedChildDetail] = []
    for link in ParentRepository.list_active_links_for_parent(db, parent.id):
        s = db.get(Student, link.student_id)
        if s and s.status != "deleted":
            children.append(build_linked_child_detail(db, link, s))
    return children


def link_parent_student(
    db: Session,
    *,
    parent_id: uuid.UUID,
    student_id: uuid.UUID,
    relationship_type: str,
    is_primary_guardian: bool,
    actor_user_id: uuid.UUID,
    ip: str | None,
) -> ParentLinkResponse:
    parent = ParentRepository.get_by_id(db, parent_id)
    if not parent:
        raise NotFoundError("Parent record not found")

    student = db.get(Student, student_id)
    if not student:
        raise NotFoundError("Student record not found")

    other_active_link = ParentRepository.get_other_active_link(
        db, student_id=student_id, exclude_parent_id=parent_id
    )
    if other_active_link:
        other_parent = ParentRepository.get_by_id(db, other_active_link.parent_id)
        other_parent_user = users_service.get_user_by_id(db, other_parent.user_id) if other_parent else None
        other_name = f"{other_parent.first_name} {other_parent.last_name}" if other_parent else "Another parent"
        other_email = f" ({other_parent_user.email})" if other_parent_user and other_parent_user.email else ""
        raise ConflictError(
            f"Student is already actively linked to parent profile '{other_name}'{other_email}. Please unlink the student from that profile before reassigning."
        )

    existing_link = ParentRepository.get_link(db, parent_id, student_id)
    if existing_link:
        if existing_link.status == "active":
            raise ConflictError("Student is already actively linked to this parent")
        existing_link.status = "active"
        existing_link.relationship_type = relationship_type
        existing_link.is_primary_guardian = is_primary_guardian
        existing_link.verification_status = "verified"
        existing_link.linked_by = actor_user_id
        existing_link.linked_at = dt.datetime.now(dt.timezone.utc)
        link = existing_link
    else:
        link = ParentStudentLink(
            parent_id=parent_id,
            student_id=student_id,
            relationship_type=relationship_type,
            is_primary_guardian=is_primary_guardian,
            verification_status="verified",
            status="active",
            linked_by=actor_user_id,
        )
        db.add(link)

    if is_primary_guardian:
        p_user = users_service.get_user_by_id(db, parent.user_id)
        student.guardian_name = f"{parent.first_name} {parent.last_name}"
        if parent.phone:
            student.guardian_phone = parent.phone
        if p_user and p_user.email:
            student.guardian_email = p_user.email

    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("parents", "users")
    db.refresh(link)

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="parent_student_linked",
        entity_type="parent_student_link",
        entity_id=str(link.id),
        metadata={"parent_id": str(parent_id), "student_id": str(student_id), "relationship_type": relationship_type},
        ip=ip,
    )

    return ParentLinkResponse(
        message="Student linked to parent successfully",
        relationship_id=link.id,
        parent_id=parent_id,
        student_id=student_id,
        relationship_type=link.relationship_type,
        is_primary_guardian=link.is_primary_guardian,
    )


def get_student_parents(db: Session, student_id: uuid.UUID) -> list[LinkedParentDetail]:
    student = db.get(Student, student_id)
    if not student:
        raise NotFoundError("Student record not found")

    results: list[LinkedParentDetail] = []
    for link in ParentRepository.list_active_links_for_student(db, student.id):
        parent = ParentRepository.get_by_id(db, link.parent_id)
        if parent:
            user = users_service.get_user_by_id(db, parent.user_id)
            results.append(
                LinkedParentDetail(
                    relationship_id=link.id,
                    parent_id=parent.id,
                    user_id=parent.user_id,
                    email=user.email if user else "",
                    first_name=parent.first_name,
                    last_name=parent.last_name,
                    phone=parent.phone,
                    relationship_type=link.relationship_type,
                    is_primary_guardian=link.is_primary_guardian,
                    verification_status=link.verification_status,
                    status=link.status,
                    linked_at=link.linked_at,
                )
            )
    return results


def update_parent_child_relationship(
    db: Session,
    *,
    parent_id: uuid.UUID,
    student_id: uuid.UUID,
    payload: UpdateRelationshipPayload,
    actor_user_id: uuid.UUID,
    ip: str | None,
) -> ParentLinkResponse:
    link = ParentRepository.get_link(db, parent_id, student_id)
    if not link:
        raise NotFoundError("Relationship link not found")

    if payload.relationship_type is not None:
        link.relationship_type = payload.relationship_type
    if payload.is_primary_guardian is not None:
        link.is_primary_guardian = payload.is_primary_guardian
    if payload.verification_status is not None:
        link.verification_status = payload.verification_status
    if payload.status is not None:
        link.status = payload.status

    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("parents", "users")
    db.refresh(link)

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="parent_student_link_updated",
        entity_type="parent_student_link",
        entity_id=str(link.id),
        ip=ip,
    )

    return ParentLinkResponse(
        message="Relationship details updated successfully",
        relationship_id=link.id,
        parent_id=parent_id,
        student_id=student_id,
        relationship_type=link.relationship_type,
        is_primary_guardian=link.is_primary_guardian,
    )


def unlink_parent_student(
    db: Session,
    *,
    parent_id: uuid.UUID,
    student_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    ip: str | None,
) -> ParentUnlinkResponse:
    link = ParentRepository.get_active_link(db, parent_id, student_id)
    if not link:
        raise NotFoundError("Active parent-student relationship link not found")

    link.status = "inactive"
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("parents", "users")

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="parent_student_unlinked",
        entity_type="parent_student_link",
        entity_id=str(link.id),
        metadata={"parent_id": str(parent_id), "student_id": str(student_id)},
        ip=ip,
    )

    return ParentUnlinkResponse(
        message="Parent and student unlinked successfully",
        parent_id=parent_id,
        student_id=student_id,
    )


def get_parent_own_profile(db: Session, user: User) -> ParentWithChildrenResponse:
    parent = get_parent_profile_for_user(db, user.id)
    return _build_parent_with_children(db, parent, user)


def update_parent_own_profile(
    db: Session, *, user: User, payload: ParentProfileUpdate, ip: str | None
) -> ParentResponse:
    parent = get_parent_profile_for_user(db, user.id)
    parent.first_name = payload.first_name.strip()
    parent.last_name = payload.last_name.strip()
    parent.phone = payload.phone.strip() if payload.phone else None
    parent.address = payload.address.strip() if payload.address else None
    if payload.profile_image is not None:
        parent.profile_image = payload.profile_image

    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespaces("parents", "users")
    db.refresh(parent)

    log_action(
        db,
        actor_user_id=user.id,
        action="parent_self_profile_updated",
        entity_type="parent",
        entity_id=str(parent.id),
        ip=ip,
    )

    return ParentResponse(
        id=parent.id,
        user_id=parent.user_id,
        email=user.email,
        first_name=parent.first_name,
        last_name=parent.last_name,
        phone=parent.phone,
        address=parent.address,
        profile_image=parent.profile_image,
        user_status=user.status,
        created_at=parent.created_at,
        updated_at=parent.updated_at,
    )


def get_parent_portal_children(db: Session, user_id: uuid.UUID) -> list[LinkedChildDetail]:
    parent = get_parent_profile_for_user(db, user_id)
    children: list[LinkedChildDetail] = []
    for link in ParentRepository.list_active_links_for_parent(db, parent.id):
        s = db.get(Student, link.student_id)
        if s and s.status != "deleted":
            children.append(build_linked_child_detail(db, link, s))
    return children


def get_parent_portal_child_detail(
    db: Session, *, user_id: uuid.UUID, student_id: uuid.UUID
) -> LinkedChildDetail:
    parent = get_parent_profile_for_user(db, user_id)
    link, student = verify_parent_child_link(db, parent.id, student_id)
    return build_linked_child_detail(db, link, student)


def get_child_attendance(
    db: Session, *, user_id: uuid.UUID, student_id: uuid.UUID
) -> AttendanceSummaryResponse:
    parent = get_parent_profile_for_user(db, user_id)
    verify_parent_child_link(db, parent.id, student_id)

    records = ParentRepository.list_attendance_records(db, student_id)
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


def get_child_academics(
    db: Session, *, user_id: uuid.UUID, student_id: uuid.UUID
) -> list[StudentMarkRead]:
    parent = get_parent_profile_for_user(db, user_id)
    verify_parent_child_link(db, parent.id, student_id)
    rows = ParentRepository.list_exam_marks_rows(db, student_id)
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


def get_child_fees(
    db: Session, *, user_id: uuid.UUID, student_id: uuid.UUID
) -> list[FeeInvoiceRead]:
    parent = get_parent_profile_for_user(db, user_id)
    verify_parent_child_link(db, parent.id, student_id)
    rows = ParentRepository.list_fee_installment_rows(db, student_id)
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


def get_child_timetable(
    db: Session, *, user_id: uuid.UUID, student_id: uuid.UUID, target_date: dt.date | None
) -> dict:
    parent = get_parent_profile_for_user(db, user_id)
    _, student = verify_parent_child_link(db, parent.id, student_id)

    try:
        from app.modules.timetable import service as timetable_service

        return timetable_service.get_child_timetable_for_parent(
            user_id,
            student.id,
            db,
            target_date=target_date,
        )
    except NotFoundError:
        pass

    active_enr = ParentRepository.get_latest_active_enrollment(db, student.id)
    section_id = active_enr.section_id if active_enr else None
    assignments = ParentRepository.list_section_assignments(db, section_id) if section_id else []

    schedule_items = []
    for a in assignments:
        sub_name = a.subject.name if a.subject else "General"
        sub_code = a.subject.code if a.subject else "GEN"
        t_name = f"{a.teacher.first_name} {a.teacher.last_name}" if a.teacher else "Instructor"
        schedule_items.append(
            {
                "subject": sub_name,
                "subject_code": sub_code,
                "teacher": t_name,
                "assignment_type": a.assignment_type,
                "schedule": "Monday - Friday (Period Assigned)",
            }
        )

    return {
        "student_id": str(student.id),
        "student_name": f"{student.first_name} {student.last_name}",
        "class_name": student.class_name,
        "section": student.section,
        "schedule": schedule_items,
        "entries": [],
        "periods": [],
        "working_days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
    }


def get_child_assignments(
    db: Session, *, user_id: uuid.UUID, student_id: uuid.UUID
) -> dict:
    parent = get_parent_profile_for_user(db, user_id)
    _, student = verify_parent_child_link(db, parent.id, student_id)
    return {
        "student_id": str(student.id),
        "student_name": f"{student.first_name} {student.last_name}",
        "class_name": student.class_name,
        "section": student.section,
        "assignments": [
            {
                "id": "asgn-01",
                "title": f"Mid-Term Revision Worksheet - {student.class_name}",
                "subject": "Mathematics",
                "due_date": (date.today() + timedelta(days=7)).isoformat(),
                "status": "Assigned",
            },
            {
                "id": "asgn-02",
                "title": "Science Lab Observation Report",
                "subject": "General Science",
                "due_date": (date.today() + timedelta(days=4)).isoformat(),
                "status": "Pending Review",
            },
        ],
    }


def get_parent_notifications(db: Session, user_id: uuid.UUID) -> list[ParentNotificationItem]:
    parent = get_parent_profile_for_user(db, user_id)
    now = datetime.now(timezone.utc)
    return [
        ParentNotificationItem(
            id="notif-1",
            title="Parent-Teacher Conference Scheduled",
            message=f"Dear {parent.first_name}, the upcoming term Parent-Teacher Conference is scheduled for next Friday. Please check the timetable.",
            category="Academic",
            created_at=now - timedelta(days=2),
            is_read=False,
        ),
        ParentNotificationItem(
            id="notif-2",
            title="Term Tuition Fee Notice",
            message="Tuition fee invoices for the upcoming term have been published. Please review under the Fees tab.",
            category="Finance",
            created_at=now - timedelta(days=5),
            is_read=True,
        ),
        ParentNotificationItem(
            id="notif-3",
            title="Sports Day Event Announcement",
            message="Annual school sports meet will be held on the 25th of this month. Parents are cordially invited to attend.",
            category="Events",
            created_at=now - timedelta(days=9),
            is_read=True,
        ),
    ]
