import datetime as dt
import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.constants import UserRole
from app.dependencies import get_client_ip, get_db, require_roles
from app.modules.academics.schemas import (
    AttendanceSummaryResponse,
    FeeInvoiceRead,
    StudentMarkRead,
)
from app.modules.parents import service as parent_service
from app.modules.parents.schemas import (
    LinkChildPayload,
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
from app.modules.users.models import User

router = APIRouter(tags=["Parents & Guardian Management"])


@router.get("/admin/parents", response_model=PaginatedParentsResponse)
def list_parents(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    search: str | None = Query(None, description="Search by name, email, or phone"),
    status: str | None = Query(None, description="Filter by account status"),
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.list_parents(db, skip=skip, limit=limit, search=search, status_filter=status)


@router.post("/admin/parents", response_model=ParentResponse, status_code=status.HTTP_201_CREATED)
def create_parent(
    request: Request,
    payload: ParentCreate,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.create_parent(
        db, payload=payload, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.get("/admin/parents/available-students")
def get_available_students_for_linking(
    search: str | None = None,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_available_students_for_linking(db, search=search)


@router.get("/admin/parents/{parent_id}", response_model=ParentWithChildrenResponse)
def get_parent_detail(
    parent_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_parent_detail(db, parent_id)


@router.put("/admin/parents/{parent_id}", response_model=ParentResponse)
def update_parent(
    parent_id: uuid.UUID,
    payload: ParentUpdate,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.update_parent(
        db, parent_id=parent_id, payload=payload, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.patch("/admin/parents/{parent_id}/status", response_model=ParentResponse)
def update_parent_status(
    parent_id: uuid.UUID,
    payload: ParentStatusUpdate,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.update_parent_status(
        db, parent_id=parent_id, payload=payload, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.delete("/admin/parents/{parent_id}", response_model=ParentDeleteResponse)
def delete_parent(
    parent_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.delete_parent(
        db, parent_id=parent_id, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.post("/admin/parents/{parent_id}/resend-invite")
@router.post("/admin/parents/{parent_id}/invite")
def resend_parent_invite(
    parent_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.resend_parent_invite(
        db, parent_id=parent_id, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.get("/admin/parents/{parent_id}/children", response_model=list[LinkedChildDetail])
def get_parent_children(
    parent_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_parent_children(db, parent_id)


@router.post("/admin/parents/{parent_id}/children", response_model=ParentLinkResponse)
def link_child_to_parent(
    parent_id: uuid.UUID,
    payload: LinkChildPayload,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.link_parent_student(
        db,
        parent_id=parent_id,
        student_id=payload.student_id,
        relationship_type=payload.relationship_type,
        is_primary_guardian=payload.is_primary_guardian,
        actor_user_id=current_user.id,
        ip=get_client_ip(request),
    )


@router.post("/admin/parents/{parent_id}/link-student/{student_id}", response_model=ParentLinkResponse)
def link_parent_to_student_legacy(
    parent_id: uuid.UUID,
    student_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.link_parent_student(
        db,
        parent_id=parent_id,
        student_id=student_id,
        relationship_type="Guardian",
        is_primary_guardian=False,
        actor_user_id=current_user.id,
        ip=get_client_ip(request),
    )


@router.get("/admin/students/{student_id}/parents", response_model=list[LinkedParentDetail])
def get_student_parents(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_student_parents(db, student_id)


@router.put("/admin/parents/{parent_id}/children/{student_id}", response_model=ParentLinkResponse)
def update_parent_child_relationship(
    parent_id: uuid.UUID,
    student_id: uuid.UUID,
    payload: UpdateRelationshipPayload,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.update_parent_child_relationship(
        db,
        parent_id=parent_id,
        student_id=student_id,
        payload=payload,
        actor_user_id=current_user.id,
        ip=get_client_ip(request),
    )


@router.delete("/admin/parents/{parent_id}/children/{student_id}", response_model=ParentUnlinkResponse)
@router.delete("/admin/parents/{parent_id}/link-student/{student_id}", response_model=ParentUnlinkResponse)
def unlink_parent_student(
    parent_id: uuid.UUID,
    student_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    return parent_service.unlink_parent_student(
        db, parent_id=parent_id, student_id=student_id, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.get("/parent/me", response_model=ParentWithChildrenResponse)
@router.get("/parent/profile", response_model=ParentWithChildrenResponse)
def get_parent_own_profile(
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_parent_own_profile(db, current_user)


@router.put("/parent/profile", response_model=ParentResponse)
def update_parent_own_profile(
    payload: ParentProfileUpdate,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.update_parent_own_profile(
        db, user=current_user, payload=payload, ip=get_client_ip(request)
    )


@router.get("/parent/children", response_model=list[LinkedChildDetail])
@router.get("/parents/me/children", response_model=list[LinkedChildDetail])
def get_parent_portal_children(
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_parent_portal_children(db, current_user.id)


@router.get("/parent/children/{student_id}", response_model=LinkedChildDetail)
def get_parent_portal_child_detail(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_parent_portal_child_detail(
        db, user_id=current_user.id, student_id=student_id
    )


@router.get("/parent/children/{student_id}/attendance", response_model=AttendanceSummaryResponse)
@router.get("/parents/me/children/{student_id}/attendance", response_model=AttendanceSummaryResponse)
def get_child_attendance(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_child_attendance(db, user_id=current_user.id, student_id=student_id)


@router.get("/parent/children/{student_id}/academics", response_model=list[StudentMarkRead])
@router.get("/parent/children/{student_id}/marks", response_model=list[StudentMarkRead])
@router.get("/parents/me/children/{student_id}/marks", response_model=list[StudentMarkRead])
def get_child_academics(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_child_academics(db, user_id=current_user.id, student_id=student_id)


@router.get("/parent/children/{student_id}/fees", response_model=list[FeeInvoiceRead])
@router.get("/parents/me/children/{student_id}/fees", response_model=list[FeeInvoiceRead])
def get_child_fees(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_child_fees(db, user_id=current_user.id, student_id=student_id)


@router.get("/parent/children/{student_id}/timetable")
def get_child_timetable(
    student_id: uuid.UUID,
    date: dt.date | None = Query(None),
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_child_timetable(
        db, user_id=current_user.id, student_id=student_id, target_date=date
    )


@router.get("/parent/children/{student_id}/assignments")
def get_child_assignments(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_child_assignments(db, user_id=current_user.id, student_id=student_id)


@router.get("/parent/notifications", response_model=list[ParentNotificationItem])
def get_parent_notifications(
    current_user: User = Depends(require_roles(UserRole.PARENT.value)),
    db: Session = Depends(get_db),
):
    return parent_service.get_parent_notifications(db, current_user.id)
