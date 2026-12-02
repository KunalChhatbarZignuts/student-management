"""Authentication, token rotation, invite activation, and password reset workflows."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy.orm import Session

from app.config import settings
from app.core.constants import LOGIN_LOCKOUT_MINUTES, MAX_FAILED_LOGIN_ATTEMPTS, UserStatus
from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError, UnauthorizedError
from app.core.security import (
    create_access_token,
    create_restricted_token,
    decode_token,
    generate_secure_token,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
)
from app.integrations.email import send_password_reset_email
from app.modules.audit.service import log_action
from app.modules.auth.refresh_token_models import RefreshToken
from app.modules.auth.repository import AuthTokenRepository, IdentifierLookupRepository
from app.modules.auth.schemas import TokenResponse
from app.modules.users import service as users_service
from app.modules.users.models import User
from app.modules.users.schemas import UserRead

MAX_FAILED_ATTEMPTS = MAX_FAILED_LOGIN_ATTEMPTS
LOCKOUT_DURATION_MINUTES = LOGIN_LOCKOUT_MINUTES


def find_user_by_identifier(db: Session, identifier: str) -> User | None:
    """Resolve user by email, student_code, enrollment_number, employee_code, or parent phone."""
    return IdentifierLookupRepository.find_user_by_identifier(db, identifier)


def handle_failed_login(db: Session, user: User | None, ip: str | None = None) -> None:
    """Increment failed login counter and apply 15-minute lockout if threshold reached."""
    if not user:
        return

    now = datetime.now(timezone.utc)
    user.failed_login_count += 1

    if user.failed_login_count >= MAX_FAILED_ATTEMPTS:
        user.locked_until = now + timedelta(minutes=LOCKOUT_DURATION_MINUTES)
        user.status = UserStatus.LOCKED.value
        log_action(
            db,
            actor_user_id=user.id,
            action="account_locked",
            entity_type="user",
            entity_id=str(user.id),
            metadata={"reason": "too_many_failed_attempts", "attempts": user.failed_login_count},
            ip=ip,
        )

    db.commit()


def reset_failed_login(db: Session, user: User, ip: str | None = None) -> None:
    """Reset failed login count and update last_login_at timestamp on successful login."""
    user.failed_login_count = 0
    user.locked_until = None
    if user.status == UserStatus.LOCKED.value:
        user.status = UserStatus.ACTIVE.value
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()


def create_refresh_token_session(
    db: Session,
    user_id: uuid.UUID,
    family_id: uuid.UUID | None = None,
    user_agent: str | None = None,
    ip: str | None = None,
) -> tuple[str, RefreshToken]:
    """Create and persist a new refresh token in the given or new token family."""
    raw_token = generate_secure_token()
    token_h = hash_token(raw_token)
    fam_id = family_id or uuid.uuid4()
    expires_at = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_DAYS)

    db_token = RefreshToken(
        user_id=user_id,
        token_hash=token_h,
        family_id=fam_id,
        expires_at=expires_at,
        user_agent=user_agent[:512] if user_agent else None,
        ip=ip[:45] if ip else None,
    )
    AuthTokenRepository.add_refresh_token(db, db_token)
    return raw_token, db_token


def authenticate_user(
    db: Session,
    *,
    identifier: str,
    password: str,
    user_agent: str | None,
    ip: str | None,
) -> tuple[TokenResponse, str | None]:
    """Authenticate credentials, enforce lockout/status, and issue JWT + refresh token."""
    user = find_user_by_identifier(db, identifier)
    is_valid = verify_password(password, user.password_hash if user else None)

    if not user or not is_valid:
        if user:
            handle_failed_login(db, user, ip=ip)
        log_action(
            db,
            action="login_failure",
            entity_type="user",
            entity_id=str(user.id) if user else None,
            metadata={"identifier": identifier},
            ip=ip,
        )
        raise UnauthorizedError("Invalid credentials", headers=None)

    if user.status != UserStatus.ACTIVE.value:
        log_action(
            db,
            actor_user_id=user.id,
            action="login_blocked_inactive",
            entity_type="user",
            entity_id=str(user.id),
            metadata={"status": user.status},
            ip=ip,
        )
        if user.status == UserStatus.LOCKED.value:
            raise ForbiddenError("Account is locked. Please try again after 15 minutes.")
        raise ForbiddenError(f"Account is {user.status}. Please contact an administrator.")

    if user.must_change_password:
        temp_token = create_restricted_token(user.id, user.role, token_type="must_change_password")
        return (
            TokenResponse(
                access_token=temp_token,
                must_change_password=True,
                temp_token=temp_token,
            ),
            None,
        )

    reset_failed_login(db, user, ip=ip)
    access_token = create_access_token(user.id, user.role)
    raw_refresh_token, _ = create_refresh_token_session(
        db,
        user_id=user.id,
        user_agent=user_agent,
        ip=ip,
    )
    log_action(
        db,
        actor_user_id=user.id,
        action="login_success",
        entity_type="user",
        entity_id=str(user.id),
        ip=ip,
    )
    return (
        TokenResponse(
            access_token=access_token,
            token_type="bearer",
            must_change_password=False,
            user=UserRead.model_validate(user),
        ),
        raw_refresh_token,
    )


def rotate_refresh_token(
    db: Session,
    raw_refresh_token: str,
    user_agent: str | None = None,
    ip: str | None = None,
) -> tuple[str, str]:
    """Rotate refresh token. Detect reuse of revoked tokens and invalidate entire family."""
    token_h = hash_token(raw_refresh_token)
    now = datetime.now(timezone.utc)

    db_token = AuthTokenRepository.get_refresh_by_hash(db, token_h)
    if not db_token:
        raise UnauthorizedError("Invalid refresh token", headers=None)

    if db_token.revoked_at is not None:
        revoke_token_family(db, db_token.family_id)
        log_action(
            db,
            actor_user_id=db_token.user_id,
            action="token_reuse_detected",
            entity_type="refresh_token",
            entity_id=str(db_token.id),
            metadata={"family_id": str(db_token.family_id)},
            ip=ip,
        )
        raise UnauthorizedError(
            "Token reuse detected. All sessions in this chain have been revoked.",
            headers=None,
        )

    if db_token.expires_at < now:
        db_token.revoked_at = now
        db.commit()
        raise UnauthorizedError("Refresh token has expired", headers=None)

    user = users_service.get_user_by_id(db, db_token.user_id)
    if not user or user.status != UserStatus.ACTIVE.value:
        raise UnauthorizedError("User account is inactive or disabled", headers=None)

    new_raw_token, new_db_token = create_refresh_token_session(
        db,
        user_id=user.id,
        family_id=db_token.family_id,
        user_agent=user_agent,
        ip=ip,
    )

    db_token.revoked_at = now
    db_token.replaced_by = new_db_token.id
    db.commit()

    new_access_token = create_access_token(user.id, user.role)
    return new_access_token, new_raw_token


def refresh_session(
    db: Session,
    *,
    raw_refresh_token: str | None,
    user_agent: str | None,
    ip: str | None,
) -> tuple[TokenResponse, str]:
    if not raw_refresh_token:
        raise UnauthorizedError("Refresh token missing")

    new_access_token, new_raw_refresh = rotate_refresh_token(
        db,
        raw_refresh_token=raw_refresh_token,
        user_agent=user_agent,
        ip=ip,
    )
    payload = decode_token(new_access_token)
    user = users_service.get_user_by_id(db, uuid.UUID(payload["sub"]))
    return (
        TokenResponse(
            access_token=new_access_token,
            token_type="bearer",
            user=UserRead.model_validate(user) if user else None,
        ),
        new_raw_refresh,
    )


def revoke_token(db: Session, raw_refresh_token: str) -> None:
    """Revoke a single refresh token session."""
    token_h = hash_token(raw_refresh_token)
    db_token = AuthTokenRepository.get_refresh_by_hash(db, token_h)
    if db_token and db_token.revoked_at is None:
        db_token.revoked_at = datetime.now(timezone.utc)
        db.commit()


def revoke_token_family(db: Session, family_id: uuid.UUID) -> None:
    """Revoke all tokens belonging to a specific family."""
    now = datetime.now(timezone.utc)
    for t in AuthTokenRepository.list_active_family_tokens(db, family_id):
        t.revoked_at = now
    db.commit()


def revoke_all_user_tokens(db: Session, user_id: uuid.UUID) -> None:
    """Revoke all active refresh tokens for a user."""
    now = datetime.now(timezone.utc)
    for t in AuthTokenRepository.list_active_user_tokens(db, user_id):
        t.revoked_at = now
    db.commit()


def accept_invite(
    db: Session,
    *,
    raw_token: str,
    new_password: str,
    ip: str | None,
) -> None:
    validate_password_strength(new_password)
    now = datetime.now(timezone.utc)
    invite = AuthTokenRepository.get_invite_by_hash(db, hash_token(raw_token))
    if not invite or invite.used_at is not None or invite.expires_at < now:
        raise BadRequestError("Invalid or expired invitation token")

    user = users_service.get_user_by_id(db, invite.user_id)
    if not user:
        raise NotFoundError("User not found")

    user.password_hash = hash_password(new_password)
    user.status = UserStatus.ACTIVE.value
    user.must_change_password = False
    invite.used_at = now

    log_action(
        db,
        actor_user_id=user.id,
        action="invite_accepted",
        entity_type="user",
        entity_id=str(user.id),
        ip=ip,
    )
    db.commit()


def request_password_reset(
    db: Session,
    *,
    email: str,
    ip: str | None,
    schedule_email: Callable[[str, str], None] | None = None,
) -> None:
    user = users_service.get_user_by_email(db, email)
    if not user or user.status != UserStatus.ACTIVE.value:
        return

    raw_token = generate_secure_token()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.RESET_EXPIRE_MINUTES)
    AuthTokenRepository.create_password_reset(
        db,
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=expires_at,
    )
    db.commit()

    if schedule_email:
        schedule_email(user.email, raw_token)
    else:
        send_password_reset_email(user.email, raw_token)

    log_action(
        db,
        actor_user_id=user.id,
        action="password_reset_requested",
        entity_type="user",
        entity_id=str(user.id),
        ip=ip,
    )


def reset_password(
    db: Session,
    *,
    raw_token: str,
    new_password: str,
    ip: str | None,
) -> None:
    validate_password_strength(new_password)
    now = datetime.now(timezone.utc)
    reset_entry = AuthTokenRepository.get_password_reset_by_hash(db, hash_token(raw_token))
    if not reset_entry or reset_entry.used_at is not None or reset_entry.expires_at < now:
        raise BadRequestError("Invalid or expired password reset token")

    user = users_service.get_user_by_id(db, reset_entry.user_id)
    if not user:
        raise NotFoundError("User not found")

    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    reset_entry.used_at = now
    revoke_all_user_tokens(db, user.id)

    log_action(
        db,
        actor_user_id=user.id,
        action="password_reset_completed",
        entity_type="user",
        entity_id=str(user.id),
        ip=ip,
    )
    db.commit()


def change_password(
    db: Session,
    *,
    user: User,
    old_password: str | None,
    new_password: str,
    ip: str | None,
) -> None:
    if user.password_hash is not None and old_password is not None:
        if not verify_password(old_password, user.password_hash):
            raise BadRequestError("Incorrect current password")

    validate_password_strength(new_password)
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    revoke_all_user_tokens(db, user.id)

    log_action(
        db,
        actor_user_id=user.id,
        action="password_changed",
        entity_type="user",
        entity_id=str(user.id),
        ip=ip,
    )
    db.commit()


def create_user_invite(
    db: Session,
    *,
    user_id: uuid.UUID,
    token_hash: str,
    expires_at: datetime,
) -> None:
    """Public service interface to issue a user invitation token."""
    AuthTokenRepository.create_invite(
        db,
        user_id=user_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )


def invalidate_open_invites(
    db: Session,
    *,
    user_id: uuid.UUID,
    now: datetime,
) -> None:
    """Public service interface to expire any unused invites for a user."""
    AuthTokenRepository.invalidate_open_invites(db, user_id, now)


def create_password_reset_token(
    db: Session,
    *,
    user_id: uuid.UUID,
    token_hash: str,
    expires_at: datetime,
) -> None:
    """Public service interface to persist an admin-triggered password reset token."""
    AuthTokenRepository.create_password_reset(
        db,
        user_id=user_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
