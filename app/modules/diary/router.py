"""School Diary module HTTP router — delegates all business logic to DiaryService."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.dependencies import get_current_user, get_db
from app.modules.diary.schemas import (
    DiaryAcknowledgementCreate,
    DiaryAcknowledgementResponse,
    DiaryConversationResolve,
    DiaryConversationResponse,
    DiaryEntryCreate,
    DiaryEntryUpdate,
    DiaryMessageCreate,
    DiaryMessageResponse,
    DiaryNotificationResponse,
    DiaryRecipientDetail,
    DiaryRetractRequest,
)
from app.modules.diary.service import DiaryService
from app.modules.users.models import User

router = APIRouter(prefix="/diary", tags=["School Diary"])


# ==========================================
# TEACHER / ADMIN ENDPOINTS
# ==========================================

@router.get("/teacher-context", response_model=dict[str, Any])
def get_teacher_context(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve assigned sections, subjects, and students for composing diary entries."""
    return DiaryService.get_teacher_context_for_user(db, current_user)


@router.post("/entries", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
def create_diary_entry(
    payload: DiaryEntryCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new diary entry as Teacher or Admin."""
    entry = DiaryService.create_entry_for_user(db, current_user, payload)
    return {"message": "Diary entry created successfully", "id": str(entry.id), "status": entry.status}


@router.get("/entries", response_model=dict[str, Any])
def list_teacher_entries(
    status: str | None = Query(default=None),
    entry_type: str | None = Query(default=None),
    section_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List authored diary entries with recipient analytics and filtering."""
    entries, total = DiaryService.list_teacher_entries_for_user(
        db=db,
        current_user=current_user,
        status_filter=status,
        entry_type=entry_type,
        section_id=section_id,
        search=search,
        limit=limit,
        offset=offset,
    )
    return {"entries": entries, "total": total, "limit": limit, "offset": offset}


@router.put("/entries/{entry_id}", response_model=dict[str, Any])
def update_diary_entry(
    entry_id: uuid.UUID,
    payload: DiaryEntryUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update diary entry details, visibility, status, or recipients."""
    entry = DiaryService.update_entry(db, entry_id, current_user, payload)
    return {"message": "Diary entry updated successfully", "id": str(entry.id), "status": entry.status}


@router.post("/entries/{entry_id}/publish", response_model=dict[str, Any])
def publish_diary_entry(
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Publish a draft diary entry to students and parents."""
    entry = DiaryService.publish_entry(db, entry_id, current_user)
    return {"message": "Diary entry published successfully", "id": str(entry.id), "status": entry.status}


@router.post("/entries/{entry_id}/retract", response_model=dict[str, Any])
def retract_diary_entry(
    entry_id: uuid.UUID,
    payload: DiaryRetractRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retract an erroneous or obsolete published diary entry."""
    entry = DiaryService.retract_entry(db, entry_id, current_user, payload.reason)
    return {"message": "Diary entry retracted", "id": str(entry.id), "status": entry.status}


@router.delete("/entries/{entry_id}", response_model=dict[str, Any])
def delete_diary_entry(
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a diary entry (author teacher or admin only)."""
    DiaryService.delete_entry(db, entry_id, current_user)
    return {"message": "Diary entry deleted successfully", "id": str(entry_id)}


@router.get("/entries/{entry_id}/recipients", response_model=list[DiaryRecipientDetail])
def get_entry_recipients(
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Inspect recipient students, read markers, and parent acknowledgements."""
    return DiaryService.get_entry_recipients(db, entry_id, current_user)


# ==========================================
# STUDENT PORTAL ENDPOINTS
# ==========================================

@router.get("/student/entries", response_model=dict[str, Any])
def list_student_entries(
    entry_type: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Student portal diary feed: published homework, feedback, remarks, notices."""
    entries, total = DiaryService.list_student_entries_for_user(
        db=db,
        current_user=current_user,
        entry_type=entry_type,
        search=search,
        limit=limit,
        offset=offset,
    )
    return {"entries": entries, "total": total}


@router.post("/student/entries/{entry_id}/read", response_model=dict[str, Any])
def mark_entry_read_by_student(
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark a diary entry as read by the authenticated student."""
    DiaryService.mark_as_read_for_student_user(db, entry_id, current_user)
    return {"message": "Marked as read", "is_read": True}


# ==========================================
# PARENT PORTAL ENDPOINTS
# ==========================================

@router.get("/parent/entries", response_model=dict[str, Any])
def list_parent_entries(
    student_id: uuid.UUID | None = Query(default=None),
    entry_type: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Parent portal diary feed: filterable by child, with acknowledgement status."""
    entries, total = DiaryService.list_parent_entries_for_user(
        db=db,
        current_user=current_user,
        student_id=student_id,
        entry_type=entry_type,
        search=search,
        limit=limit,
        offset=offset,
    )
    return {"entries": entries, "total": total}


@router.post("/parent/entries/{entry_id}/acknowledge", response_model=DiaryAcknowledgementResponse)
def acknowledge_entry(
    entry_id: uuid.UUID,
    payload: DiaryAcknowledgementCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Parent one-click signature/acknowledgement of a published diary entry."""
    return DiaryService.acknowledge_entry_for_user(db, entry_id, current_user, payload)


# ==========================================
# CONVERSATIONS & MESSAGING ENDPOINTS
# ==========================================

@router.post("/conversations", response_model=dict[str, Any])
def get_or_create_conversation(
    entry_id: uuid.UUID = Query(...),
    student_id: uuid.UUID = Query(...),
    parent_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Access or initialize 1-on-1 parent-teacher conversation thread."""
    conv = DiaryService.open_conversation_for_user(
        db, entry_id, student_id, parent_id, current_user
    )
    return {"conversation_id": str(conv.id), "status": conv.status}


@router.get("/conversations/{conversation_id}", response_model=DiaryConversationResponse)
def get_conversation_details(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch conversation thread with messages."""
    return DiaryService.get_conversation_details_for_user(db, conversation_id, current_user)


@router.post("/conversations/{conversation_id}/messages", response_model=DiaryMessageResponse)
def post_conversation_message(
    conversation_id: uuid.UUID,
    payload: DiaryMessageCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Post a reply in a diary conversation thread."""
    msg = DiaryService.post_message(db, conversation_id, current_user, payload)
    return {
        "id": msg.id,
        "conversation_id": msg.conversation_id,
        "sender_user_id": msg.sender_user_id,
        "sender_role": msg.sender_role,
        "sender_name": msg.sender_name,
        "message": msg.message,
        "attachments": msg.attachments or [],
        "is_read": msg.is_read,
        "read_at": msg.read_at,
        "created_at": msg.created_at,
    }


@router.post("/conversations/{conversation_id}/resolve", response_model=dict[str, Any])
def resolve_conversation(
    conversation_id: uuid.UUID,
    payload: DiaryConversationResolve,
    close: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark a conversation thread as RESOLVED or CLOSED."""
    conv = DiaryService.resolve_conversation(db, conversation_id, current_user, payload.resolution_notes, close)
    return {"message": f"Conversation marked as {conv.status}", "status": conv.status}


# ==========================================
# IN-APP NOTIFICATIONS
# ==========================================

@router.get("/notifications", response_model=list[DiaryNotificationResponse])
def get_diary_notifications(
    unread_only: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve in-app notifications related to diary updates and messages."""
    return DiaryService.get_user_notifications(db, current_user.id, unread_only)


@router.post("/notifications/mark-read", response_model=dict[str, Any])
def mark_all_notifications_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark all diary notifications as read for current user."""
    DiaryService.mark_notifications_read(db, current_user.id)
    return {"message": "All notifications marked as read"}
