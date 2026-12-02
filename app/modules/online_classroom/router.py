import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, WebSocket, status
from sqlalchemy.orm import Session

from app.core.constants import UserRole
from app.dependencies import get_current_teacher, get_db, require_roles
from app.modules.online_classroom import ws_handler
from app.modules.teachers.models import Teacher
from app.modules.users.models import User
from app.modules.online_classroom.schemas import (
    AdminOnlineClassCreate,
    MeetingTokenResponse,
    OnlineClassCreate,
    OnlineClassDetailResponse,
    OnlineClassListResponse,
    OnlineClassPermissionsUpdate,
    OnlineClassResponse,
    OnlineClassStatsResponse,
    OnlineClassUpdate,
    PreJoinResponse,
)
from app.modules.online_classroom.ws_manager import ws_manager
from app.modules.online_classroom.livekit_service import LiveKitTokenService
from app.modules.online_classroom.service import OnlineClassroomService

router = APIRouter(tags=["Online Classroom"])


# ============================================================================
# TEACHER ENDPOINTS
# ============================================================================

@router.post(
    "/teacher/online-classes",
    response_model=OnlineClassResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Schedule or create an online class",
)
async def create_online_class(
    data: OnlineClassCreate,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Teacher creates an independent online class with optional student participant selection."""
    online_class = OnlineClassroomService.create_online_class(db, teacher.id, data)
    resp = OnlineClassroomService._format_class_response(online_class)
    await ws_manager.broadcast_global("CLASS_CREATED", {"class_id": str(online_class.id), "title": online_class.title, "status": online_class.status})
    return resp


@router.get(
    "/teacher/online-classes",
    response_model=OnlineClassListResponse,
    summary="List teacher's online classes",
)
def list_teacher_online_classes(
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    search: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Retrieve scheduled, live, and completed classes for the logged-in teacher."""
    OnlineClassroomService.auto_expire_overdue_classes(db)
    items, total = OnlineClassroomService.list_classes_for_teacher(
        db, teacher.id, status_filter=status_filter, search=search, page=page, size=size
    )
    return OnlineClassListResponse(items=items, total=total, page=page, size=size)


@router.get(
    "/teacher/online-classes/students",
    summary="Search students for online class invitation",
)
def search_students_for_teacher(
    search: Annotated[str | None, Query()] = None,
    grade_id: Annotated[uuid.UUID | None, Query()] = None,
    section_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    current_user: User = Depends(require_roles(UserRole.TEACHER.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Allow teachers and administrators to search and select enrolled students when scheduling an online class."""
    return OnlineClassroomService.search_students_for_invitation(
        db, search=search, grade_id=grade_id, section_id=section_id, limit=limit
    )


@router.get(
    "/teacher/online-classes/stats",
    response_model=OnlineClassStatsResponse,
    summary="Get teacher's online classroom statistics",
)
def get_teacher_online_class_stats(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Get metrics for teacher dashboard: upcoming, live, completed, participants."""
    return OnlineClassroomService.get_teacher_stats(db, teacher.id)



@router.get(
    "/teacher/online-classes/{class_id}",
    response_model=OnlineClassDetailResponse,
    summary="Get teacher's online class details and participant roster",
)
def get_teacher_online_class(
    class_id: uuid.UUID,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Get specific online class configuration and assigned student roster."""
    OnlineClassroomService.get_online_class_for_teacher(db, class_id, teacher.id)
    return OnlineClassroomService.get_online_class_detail(db, class_id)


@router.put(
    "/teacher/online-classes/{class_id}",
    response_model=OnlineClassResponse,
    summary="Update scheduled online class",
)
async def update_teacher_online_class(
    class_id: uuid.UUID,
    data: OnlineClassUpdate,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Update title, schedule, or participant list before class starts."""
    updated = OnlineClassroomService.update_online_class(db, class_id, teacher.id, data)
    resp = OnlineClassroomService._format_class_response(updated)
    await ws_manager.broadcast_global("CLASS_UPDATED", {"class_id": str(updated.id), "title": updated.title, "status": updated.status})
    return resp


@router.delete(
    "/teacher/online-classes/{class_id}",
    response_model=OnlineClassResponse,
    summary="Cancel scheduled online class",
)
async def cancel_teacher_online_class(
    class_id: uuid.UUID,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Cancel a scheduled online class."""
    cancelled = OnlineClassroomService.cancel_online_class(db, class_id, teacher.id)
    resp = OnlineClassroomService._format_class_response(cancelled)
    await ws_manager.broadcast_global("CLASS_UPDATED", {"class_id": str(cancelled.id), "title": cancelled.title, "status": cancelled.status})
    return resp


@router.post(
    "/teacher/online-classes/{class_id}/start",
    response_model=OnlineClassResponse,
    summary="Start live online class session",
)
async def start_teacher_online_class(
    class_id: uuid.UUID,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Transition online class to LIVE and create active meeting session."""
    started = OnlineClassroomService.start_online_class(db, class_id, teacher)
    resp = OnlineClassroomService._format_class_response(started)
    await ws_manager.broadcast_global("CLASS_STARTED", {"class_id": str(started.id), "title": started.title, "status": started.status})
    return resp


@router.post(
    "/teacher/online-classes/{class_id}/end",
    response_model=OnlineClassResponse,
    summary="End live online class session",
)
async def end_teacher_online_class(
    class_id: uuid.UUID,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Conclude meeting session and mark class status as COMPLETED."""
    ended = OnlineClassroomService.end_online_class(db, class_id, teacher.id)
    await ws_manager.terminate_room(
        class_id=class_id,
        reason="Teacher has ended the class session for all participants",
    )
    resp = OnlineClassroomService._format_class_response(ended)
    await ws_manager.broadcast_global("CLASS_ENDED", {"class_id": str(ended.id), "title": ended.title, "status": ended.status})
    return resp


@router.post(
    "/teacher/online-classes/{class_id}/token",
    response_model=MeetingTokenResponse,
    summary="Generate teacher room connection token",
)
def get_teacher_meeting_token(
    class_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.TEACHER.value)),
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Generate cryptographically signed LiveKit token with host and admin privileges."""
    online_class = OnlineClassroomService.get_teacher_class_for_token(db, class_id, teacher.id)
    return LiveKitTokenService.generate_teacher_token(
        class_id=online_class.id,
        room_name=online_class.room_name,
        user=current_user,
        teacher=teacher,
        duration_minutes=online_class.expected_duration_minutes,
    )


# ============================================================================
# STUDENT ENDPOINTS
# ============================================================================

@router.get(
    "/student/online-classes",
    response_model=OnlineClassListResponse,
    summary="List student's assigned online classes",
)
def list_student_online_classes(
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """List online classes the student is authorized to attend."""
    OnlineClassroomService.auto_expire_overdue_classes(db)
    student = OnlineClassroomService.resolve_student_for_user(db, current_user.id)
    items, total = OnlineClassroomService.list_classes_for_student(
        db, student.id, status_filter=status_filter, page=page, size=size
    )
    return OnlineClassListResponse(items=items, total=total, page=page, size=size)


@router.get(
    "/student/online-classes/{class_id}/pre-join",
    response_model=PreJoinResponse,
    summary="Pre-join check for student before entering classroom",
)
def get_student_pre_join_status(
    class_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """Validates authorization, timing window, and returns hardware permission policies."""
    student = OnlineClassroomService.resolve_student_for_user(db, current_user.id)
    return OnlineClassroomService.get_pre_join_info(db, class_id, student.id)


@router.get(
    "/student/online-classes/{class_id}",
    response_model=OnlineClassDetailResponse,
    summary="Get online class details for student",
)
def get_student_online_class_detail(
    class_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """View details, materials, and recordings of an assigned class."""
    return OnlineClassroomService.get_student_class_detail(db, class_id, current_user.id)


@router.post(
    "/student/online-classes/{class_id}/token",
    response_model=MeetingTokenResponse,
    summary="Generate student room connection token",
)
def get_student_meeting_token(
    class_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value)),
    db: Session = Depends(get_db),
):
    """Validate pre-join eligibility and generate student LiveKit token."""
    online_class, student = OnlineClassroomService.get_student_class_for_token(db, class_id, current_user.id)

    return LiveKitTokenService.generate_student_token(
        class_id=online_class.id,
        room_name=online_class.room_name,
        user=current_user,
        student=student,
        duration_minutes=online_class.expected_duration_minutes,
        allow_mic=online_class.allow_student_mic,
        allow_cam=online_class.allow_student_cam,
        allow_chat=online_class.allow_student_chat,
    )


# ============================================================================
# ADMIN ENDPOINTS
# ============================================================================

@router.get(
    "/admin/online-classes",
    response_model=OnlineClassListResponse,
    summary="Administrator view of all online classes",
)
def list_admin_online_classes(
    teacher_id: Annotated[uuid.UUID | None, Query()] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    search: Annotated[str | None, Query()] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Administrative oversight of scheduled, ongoing, and past classes across the school."""
    OnlineClassroomService.auto_expire_overdue_classes(db)
    items, total = OnlineClassroomService.list_all_classes_admin(
        db,
        teacher_id=teacher_id,
        status_filter=status_filter,
        search=search,
        date_from=date_from,
        date_to=date_to,
        page=page,
        size=size,
    )
    return OnlineClassListResponse(items=items, total=total, page=page, size=size)


@router.get(
    "/admin/online-classes/stats",
    response_model=OnlineClassStatsResponse,
    summary="Get school-wide online classroom metrics",
)
def get_admin_online_class_stats(
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Get system-wide metrics: total scheduled, ongoing live, completed, recording count."""
    OnlineClassroomService.auto_expire_overdue_classes(db)
    return OnlineClassroomService.get_admin_stats(db)


@router.get(
    "/admin/online-classes/{class_id}",
    response_model=OnlineClassDetailResponse,
    summary="Administrator view of online class details and session logs",
)
def get_admin_online_class_detail(
    class_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Administrator audit of class configuration, roster, and session data."""
    return OnlineClassroomService.get_online_class_detail(db, class_id)


@router.post(
    "/admin/online-classes/{class_id}/observer-token",
    response_model=MeetingTokenResponse,
    summary="Generate administrator observer token",
)
async def get_admin_observer_token(
    class_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Generate authorized observer token with explicit in-room broadcast announcement."""
    online_class = OnlineClassroomService.get_admin_observer_class(db, class_id)

    # Broadcast notification to room via WebSocket
    await ws_manager.broadcast(
        class_id=class_id,
        message={
            "type": "OBSERVER_JOINED",
            "payload": {
                "admin_email": current_user.email,
                "text": "Administrator has joined as an authorized observer.",
            },
        },
    )

    return LiveKitTokenService.generate_observer_token(
        class_id=online_class.id,
        room_name=online_class.room_name,
        user=current_user,
        duration_minutes=online_class.expected_duration_minutes,
    )


@router.post(
    "/admin/online-classes",
    response_model=OnlineClassResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Administrator schedules an online class for an instructor",
)
async def create_admin_online_class(
    data: AdminOnlineClassCreate,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    created = OnlineClassroomService.create_admin_online_class(db, data)
    resp = OnlineClassroomService._format_class_response(created)
    await ws_manager.broadcast_global("CLASS_CREATED", {"class_id": str(created.id), "title": created.title, "status": created.status})
    return resp


@router.patch(
    "/admin/online-classes/{class_id}/permissions",
    response_model=OnlineClassResponse,
    summary="Administrator updates student permissions for an online class",
)
async def update_admin_class_permissions(
    class_id: uuid.UUID,
    payload: OnlineClassPermissionsUpdate,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    online_class = OnlineClassroomService.update_admin_class_permissions(db, class_id, payload)

    # Broadcast updated permissions to active room participants if live
    await ws_manager.broadcast(
        class_id=class_id,
        message={
            "type": "PERMISSIONS_UPDATED",
            "payload": {
                "allow_student_mic": online_class.allow_student_mic,
                "allow_student_cam": online_class.allow_student_cam,
                "allow_student_chat": online_class.allow_student_chat,
                "allow_student_whiteboard": online_class.allow_student_whiteboard,
            },
        },
    )
    await ws_manager.broadcast_global("CLASS_UPDATED", {"class_id": str(online_class.id), "title": online_class.title, "status": online_class.status})

    return OnlineClassroomService._format_class_response(online_class)


@router.post(
    "/admin/online-classes/{class_id}/terminate",
    response_model=OnlineClassResponse,
    summary="Administrator force-terminates an active live class",
)
async def terminate_admin_online_class(
    class_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    ended = OnlineClassroomService.terminate_admin_online_class(db, class_id)
    await ws_manager.terminate_room(class_id, reason="Session terminated by administrator governance")
    resp = OnlineClassroomService._format_class_response(ended)
    await ws_manager.broadcast_global("CLASS_ENDED", {"class_id": str(ended.id), "title": ended.title, "status": ended.status})
    return resp


# ============================================================================
# REAL-TIME GLOBAL FEED WEBSOCKET ENDPOINT (Live Updates for Dashboards)
# ============================================================================

@router.websocket("/online-classes/feed/ws")
async def online_classroom_feed_websocket(
    websocket: WebSocket,
    client_id: str = Query(...),
):
    """Global WebSocket connection for dashboards (Admin, Student, Teacher) to receive real-time class feed updates."""
    await ws_handler.handle_feed_websocket(websocket, client_id)


# ============================================================================
# REAL-TIME WEBSOCKET ENDPOINT (Whiteboard, Chat & Events)
# ============================================================================

@router.websocket("/online-classes/{class_id}/ws")
async def classroom_websocket_endpoint(
    websocket: WebSocket,
    class_id: uuid.UUID,
    client_id: str = Query(...),
    db: Session = Depends(get_db),
):
    """Real-time bidirectional hub for whiteboard synchronization, chat, and room notifications."""
    await ws_handler.handle_classroom_websocket(websocket, class_id, client_id, db)
