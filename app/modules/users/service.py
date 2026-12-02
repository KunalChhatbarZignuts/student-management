"""User management business workflows."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.core.constants import UserRole, UserStatus
from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.security import (
    generate_secure_token,
    hash_password,
    hash_token,
    validate_password_strength,
)
from app.integrations.email import send_invite_email, send_password_reset_email
from app.modules.audit.service import log_action
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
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


def get_system_overview(db: Session) -> SystemOverviewResponse:
    from app.core.cache import cache_service

    return cache_service.get_or_set_model(
        "users",
        "system_overview",
        lambda: SystemOverviewResponse(**UserRepository.get_system_counts(db), system_status="healthy"),
        model_type=SystemOverviewResponse,
        ttl=30,
    )


def create_admin_account(
    db: Session,
    *,
    payload: CreateAdminRequest,
    actor_user_id: uuid.UUID,
    ip: str | None,
) -> UserRead:
    email_clean = payload.email.strip().lower()
    if UserRepository.get_by_email(db, email_clean):
        raise ConflictError(f"A user with email '{payload.email}' already exists in the system.")

    now = datetime.now(timezone.utc)
    password_hash = None
    admin_status = UserStatus.INVITED.value
    if payload.password:
        validate_password_strength(payload.password)
        password_hash = hash_password(payload.password)
        admin_status = UserStatus.ACTIVE.value

    new_admin = User(
        id=uuid.uuid4(),
        email=email_clean,
        password_hash=password_hash,
        role=UserRole.ADMIN.value,
        status=admin_status,
        admin_permissions=payload.permissions or [],
        must_change_password=True,
        failed_login_count=0,
        created_at=now,
        updated_at=now,
    )
    UserRepository.add(db, new_admin, flush=True)

    raw_token = None
    if not payload.password:
        from app.modules.auth import service as auth_service

        raw_token = generate_secure_token()
        auth_service.create_user_invite(
            db,
            user_id=new_admin.id,
            token_hash=hash_token(raw_token),
            expires_at=now + timedelta(hours=settings.INVITE_EXPIRE_HOURS),
        )

    log_action(
        db,
        actor_user_id=actor_user_id,
        action="admin_provisioned",
        entity_type="user",
        entity_id=str(new_admin.id),
        metadata={
            "admin_email": email_clean,
            "first_name": payload.first_name,
            "last_name": payload.last_name,
            "permissions": payload.permissions or [],
            "direct_password_set": bool(payload.password),
        },
        ip=ip,
    )
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespace("users")
    db.refresh(new_admin)

    if raw_token:
        try:
            send_invite_email(new_admin.email, raw_token)
        except Exception:
            pass

    return UserRead.model_validate(new_admin)


def update_admin_permissions(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: UpdateAdminPermissionsRequest,
    actor_user_id: uuid.UUID,
    ip: str | None,
) -> UserRead:
    admin_user = UserRepository.get_by_id(db, user_id)
    if not admin_user:
        raise NotFoundError("User not found")
    if admin_user.role != UserRole.ADMIN.value:
        raise BadRequestError("Granular module permissions can only be configured for Administrator accounts.")

    admin_user.admin_permissions = payload.permissions
    log_action(
        db,
        actor_user_id=actor_user_id,
        action="admin_permissions_updated",
        entity_type="user",
        entity_id=str(admin_user.id),
        metadata={"permissions": payload.permissions},
        ip=ip,
    )
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespace("users")
    db.refresh(admin_user)
    return UserRead.model_validate(admin_user)


def list_users(
    db: Session,
    *,
    role: str | None = None,
    status_filter: str | None = None,
    search: str | None = None,
    skip: int = 0,
    limit: int = 20,
) -> PaginatedUsersResponse:
    from app.core.cache import cache_service

    key = cache_service.build_key(role=role, status=status_filter, search=search, skip=skip, limit=limit)

    def _load() -> PaginatedUsersResponse:
        users, total = UserRepository.list_paginated(
            db,
            role=role,
            status=status_filter,
            search=search,
            skip=skip,
            limit=limit,
        )
        return PaginatedUsersResponse(
            items=[UserRead.model_validate(u) for u in users],
            total=total,
            skip=skip,
            limit=limit,
        )

    return cache_service.get_or_set_model(
        "users",
        key,
        _load,
        model_type=PaginatedUsersResponse,
        ttl=30,
    )


def _assert_can_manage_user(target: User, actor: User, action_verb: str) -> None:
    if target.role == UserRole.SUPER_ADMIN.value and action_verb in ("suspended", "deactivated"):
        raise ForbiddenError(f"Super-admin account cannot be {action_verb}")
    if target.role == UserRole.ADMIN.value and actor.role != UserRole.SUPER_ADMIN.value:
        singular = {"suspended": "suspend", "activated": "activate", "deactivated": "deactivate"}[action_verb]
        raise ForbiddenError(f"Only Super-Admin can {singular} an Administrator account")


def suspend_user_account(
    db: Session, *, user_id: uuid.UUID, actor: User, ip: str | None
) -> UserStatusUpdateResponse:
    user = UserRepository.get_by_id(db, user_id)
    if not user:
        raise NotFoundError("User not found")
    _assert_can_manage_user(user, actor, "suspended")

    user.status = UserStatus.SUSPENDED.value
    from app.modules.auth import service as auth_service

    auth_service.revoke_all_user_tokens(db, user.id)
    log_action(db, actor_user_id=actor.id, action="user_suspended", entity_type="user", entity_id=str(user.id), ip=ip)
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespace("users")

    return UserStatusUpdateResponse(
        id=user.id,
        email=user.email,
        role=user.role,
        status=user.status,
        message="User account suspended successfully",
    )


def activate_user_account(
    db: Session, *, user_id: uuid.UUID, actor: User, ip: str | None
) -> UserStatusUpdateResponse:
    user = UserRepository.get_by_id(db, user_id)
    if not user:
        raise NotFoundError("User not found")
    _assert_can_manage_user(user, actor, "activated")

    user.status = UserStatus.ACTIVE.value
    user.failed_login_count = 0
    user.locked_until = None
    log_action(db, actor_user_id=actor.id, action="user_activated", entity_type="user", entity_id=str(user.id), ip=ip)
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespace("users")

    return UserStatusUpdateResponse(
        id=user.id,
        email=user.email,
        role=user.role,
        status=user.status,
        message="User account activated successfully",
    )


def deactivate_user_account(
    db: Session, *, user_id: uuid.UUID, actor: User, ip: str | None
) -> UserStatusUpdateResponse:
    user = UserRepository.get_by_id(db, user_id)
    if not user:
        raise NotFoundError("User not found")
    _assert_can_manage_user(user, actor, "deactivated")

    user.status = UserStatus.DEACTIVATED.value
    from app.modules.auth import service as auth_service

    auth_service.revoke_all_user_tokens(db, user.id)
    log_action(db, actor_user_id=actor.id, action="user_deactivated", entity_type="user", entity_id=str(user.id), ip=ip)
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespace("users")

    return UserStatusUpdateResponse(
        id=user.id,
        email=user.email,
        role=user.role,
        status=user.status,
        message="User account deactivated successfully",
    )


def resend_user_invite(
    db: Session, *, user_id: uuid.UUID, actor_user_id: uuid.UUID, ip: str | None
) -> ResendInviteResponse:
    user = UserRepository.get_by_id(db, user_id)
    if not user:
        raise NotFoundError("User not found")
    if user.status not in (UserStatus.INVITED.value, UserStatus.PENDING.value):
        raise BadRequestError(f"Cannot resend invite: user status is '{user.status}'")

    from app.modules.auth import service as auth_service

    now = datetime.now(timezone.utc)
    auth_service.invalidate_open_invites(db, user_id=user.id, now=now)

    raw_token = generate_secure_token()
    expires_at = now + timedelta(hours=settings.INVITE_EXPIRE_HOURS)
    auth_service.create_user_invite(
        db,
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=expires_at,
    )
    user.status = UserStatus.INVITED.value
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespace("users")

    send_invite_email(user.email, raw_token)
    log_action(db, actor_user_id=actor_user_id, action="invite_resent", entity_type="user", entity_id=str(user.id), ip=ip)

    return ResendInviteResponse(
        message="New invitation email dispatched successfully",
        invite_token=raw_token,
        expires_at=expires_at,
    )


def trigger_user_password_reset(
    db: Session, *, user_id: uuid.UUID, actor_user_id: uuid.UUID, ip: str | None
) -> TriggerPasswordResetResponse:
    user = UserRepository.get_by_id(db, user_id)
    if not user:
        raise NotFoundError("User not found")

    from app.modules.auth import service as auth_service

    raw_token = generate_secure_token()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.RESET_EXPIRE_MINUTES)
    auth_service.create_password_reset_token(
        db,
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=expires_at,
    )
    db.commit()
    from app.core.cache import cache_service

    cache_service.invalidate_namespace("users")

    send_password_reset_email(user.email, raw_token)
    log_action(
        db,
        actor_user_id=actor_user_id,
        action="admin_triggered_password_reset",
        entity_type="user",
        entity_id=str(user.id),
        ip=ip,
    )

    return TriggerPasswordResetResponse(message="Password reset link sent to user email")


def get_user_by_id(db: Session, user_id: uuid.UUID) -> User | None:
    """Public service lookup for a user by UUID."""
    return UserRepository.get_by_id(db, user_id)


def get_user_by_email(db: Session, email: str) -> User | None:
    """Public service lookup for a user by email address."""
    return UserRepository.get_by_email(db, email)


def create_user_account(db: Session, user: User, *, flush: bool = True) -> User:
    """Public service helper to persist a newly constructed User entity."""
    return UserRepository.add(db, user, flush=flush)
