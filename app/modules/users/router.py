import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.constants import UserRole
from app.dependencies import get_client_ip, get_db, require_roles
from app.modules.users import service as users_service
from app.modules.users.models import User
from app.modules.users.schemas import (
    CreateAdminRequest,
    PaginatedUsersResponse,
    ResendInviteResponse,
    SystemOverviewResponse,
    TriggerPasswordResetResponse,
    UpdateAdminPermissionsRequest,
    UserRead,
    UserStatusUpdateResponse,
)

router = APIRouter(prefix="/admin/users", tags=["Admin - User Management"])


@router.get("/system-overview", response_model=SystemOverviewResponse)
def get_system_overview(
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Super-Admin only: System-wide user statistics and platform status."""
    return users_service.get_system_overview(db)


@router.post("/create-admin", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_admin(
    payload: CreateAdminRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Super-Admin only: Provision a new school Administrator and send an invitation."""
    return users_service.create_admin_account(
        db,
        payload=payload,
        actor_user_id=current_user.id,
        ip=get_client_ip(request),
    )


@router.patch("/{user_id}/permissions", response_model=UserRead)
def update_admin_permissions(
    user_id: uuid.UUID,
    payload: UpdateAdminPermissionsRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Super-Admin only: Update an Administrator's allowed module access permissions."""
    return users_service.update_admin_permissions(
        db,
        user_id=user_id,
        payload=payload,
        actor_user_id=current_user.id,
        ip=get_client_ip(request),
    )


@router.get("", response_model=PaginatedUsersResponse)
def list_users(
    role: str | None = Query(None, description="Filter by user role"),
    status: str | None = Query(None, description="Filter by account status"),
    search: str | None = Query(None, description="Search by email, name, student ID, or enrollment number"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """List users with filtering, eager profile loading, and comprehensive search."""
    return users_service.list_users(
        db,
        role=role,
        status_filter=status,
        search=search,
        skip=skip,
        limit=limit,
    )


@router.patch("/{user_id}/suspend", response_model=UserStatusUpdateResponse)
def suspend_user(
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Suspend a user account and immediately revoke all their active sessions."""
    return users_service.suspend_user_account(db, user_id=user_id, actor=current_user, ip=get_client_ip(request))


@router.patch("/{user_id}/activate", response_model=UserStatusUpdateResponse)
def activate_user(
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Activate a suspended or locked user account."""
    return users_service.activate_user_account(db, user_id=user_id, actor=current_user, ip=get_client_ip(request))


@router.patch("/{user_id}/deactivate", response_model=UserStatusUpdateResponse)
def deactivate_user(
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Deactivate a user account (never hard-delete). Revokes all active sessions."""
    return users_service.deactivate_user_account(db, user_id=user_id, actor=current_user, ip=get_client_ip(request))


@router.post("/{user_id}/resend-invite", response_model=ResendInviteResponse)
def resend_invite(
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Generate and dispatch a new 48-hour invitation link for a pending/invited user."""
    return users_service.resend_user_invite(
        db, user_id=user_id, actor_user_id=current_user.id, ip=get_client_ip(request)
    )


@router.post("/{user_id}/trigger-password-reset", response_model=TriggerPasswordResetResponse)
def trigger_password_reset(
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Admin triggers a password reset email for a user. Admin never sees or sets password."""
    return users_service.trigger_user_password_reset(
        db, user_id=user_id, actor_user_id=current_user.id, ip=get_client_ip(request)
    )
