import logging

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Request, Response
from sqlalchemy.orm import Session

from app.config import settings
from app.core.jobs import enqueue_job
from app.core.rate_limit import limiter
from app.dependencies import get_client_ip, get_current_restricted_user, get_current_user, get_db
from app.integrations.email import send_password_reset_email
from app.modules.audit.service import log_action
from app.modules.auth import service as auth_service
from app.modules.auth.schemas import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RefreshTokenRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from app.modules.users.models import User
from app.modules.users.schemas import UserRead

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication"])

COOKIE_NAME = "refresh_token"
ADMIN_COOKIE_NAME = "admin_refresh_token"
STUDENT_COOKIE_NAME = "student_refresh_token"


def _get_cookie_name(request: Request) -> str:
    portal_header = (
        request.headers.get("x-portal-client")
        or request.headers.get("x-client-portal")
        or ""
    ).lower()
    if portal_header in ("admin", "admin_portal"):
        return ADMIN_COOKIE_NAME
    if portal_header in ("student", "student_portal", "parent"):
        return STUDENT_COOKIE_NAME

    origin = (request.headers.get("origin") or request.headers.get("referer") or "").lower()
    if ":3000" in origin:
        return ADMIN_COOKIE_NAME
    if ":3001" in origin:
        return STUDENT_COOKIE_NAME
    return COOKIE_NAME


def _set_refresh_cookie(response: Response, refresh_token: str, cookie_name: str = COOKIE_NAME) -> None:
    response.set_cookie(
        key=cookie_name,
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="strict",
        max_age=settings.REFRESH_TOKEN_DAYS * 24 * 3600,
        path="/api/v1/auth",
    )


def _clear_refresh_cookie(response: Response, cookie_name: str | None = None) -> None:
    names_to_clear = [cookie_name] if cookie_name else [COOKIE_NAME, ADMIN_COOKIE_NAME, STUDENT_COOKIE_NAME]
    for name in names_to_clear:
        if name:
            response.delete_cookie(
                key=name,
                path="/api/v1/auth",
                httponly=True,
                samesite="strict",
            )


@router.post("/login", response_model=TokenResponse)
@limiter.limit("5/minute")
def login(
    request: Request,
    response: Response,
    payload: LoginRequest,
    db: Session = Depends(get_db),
):
    """Authenticate with identifier (email/student_code/employee_code) + password."""
    ip = get_client_ip(request)
    token_resp, raw_refresh_token = auth_service.authenticate_user(
        db,
        identifier=payload.identifier,
        password=payload.password,
        user_agent=request.headers.get("user-agent"),
        ip=ip,
    )
    if raw_refresh_token:
        cookie_name = _get_cookie_name(request)
        _set_refresh_cookie(response, raw_refresh_token, cookie_name=cookie_name)
    return token_resp


@router.post("/refresh", response_model=TokenResponse)
def refresh_token_endpoint(
    request: Request,
    response: Response,
    body: RefreshTokenRequest | None = None,
    cookie_token: str | None = Cookie(default=None, alias=COOKIE_NAME),
    admin_cookie_token: str | None = Cookie(default=None, alias=ADMIN_COOKIE_NAME),
    student_cookie_token: str | None = Cookie(default=None, alias=STUDENT_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    """Rotate refresh token. Accepts token from portal-specific cookie, legacy cookie, or request body."""
    cookie_name = _get_cookie_name(request)
    if cookie_name == ADMIN_COOKIE_NAME:
        raw_token = admin_cookie_token or cookie_token or student_cookie_token
    elif cookie_name == STUDENT_COOKIE_NAME:
        raw_token = student_cookie_token or cookie_token or admin_cookie_token
    else:
        raw_token = cookie_token or admin_cookie_token or student_cookie_token

    if not raw_token and body:
        raw_token = body.refresh_token

    token_resp, new_raw_refresh = auth_service.refresh_session(
        db,
        raw_refresh_token=raw_token,
        user_agent=request.headers.get("user-agent"),
        ip=get_client_ip(request),
    )
    _set_refresh_cookie(response, new_raw_refresh, cookie_name=cookie_name)
    return token_resp


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    body: RefreshTokenRequest | None = None,
    cookie_token: str | None = Cookie(default=None, alias=COOKIE_NAME),
    admin_cookie_token: str | None = Cookie(default=None, alias=ADMIN_COOKIE_NAME),
    student_cookie_token: str | None = Cookie(default=None, alias=STUDENT_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    """Log out current session and revoke refresh token."""
    cookie_name = _get_cookie_name(request)
    raw_token = (
        (admin_cookie_token if cookie_name == ADMIN_COOKIE_NAME else None)
        or (student_cookie_token if cookie_name == STUDENT_COOKIE_NAME else None)
        or cookie_token
        or (body.refresh_token if body else None)
    )
    if raw_token:
        auth_service.revoke_token(db, raw_token)

    _clear_refresh_cookie(response, cookie_name=cookie_name)
    return MessageResponse(message="Logged out successfully")


@router.post("/logout-all", response_model=MessageResponse)
def logout_all(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke all refresh sessions for the authenticated user."""
    auth_service.revoke_all_user_tokens(db, current_user.id)
    _clear_refresh_cookie(response)
    log_action(
        db,
        actor_user_id=current_user.id,
        action="logout_all_sessions",
        entity_type="user",
        entity_id=str(current_user.id),
    )
    return MessageResponse(message="All sessions revoked successfully")


@router.post("/accept-invite", response_model=MessageResponse)
@limiter.limit("5/minute")
def accept_invite(
    request: Request,
    payload: AcceptInviteRequest,
    db: Session = Depends(get_db),
):
    """Activate account using single-use 48h invite token."""
    auth_service.accept_invite(
        db,
        raw_token=payload.token,
        new_password=payload.new_password,
        ip=get_client_ip(request),
    )
    return MessageResponse(message="Account activated successfully. You may now log in.")


@router.post("/forgot-password", response_model=MessageResponse)
@limiter.limit("3/minute")
def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Send single-use 30 min reset link. Returns same generic response to prevent user enumeration."""
    auth_service.request_password_reset(
        db,
        email=payload.email,
        ip=get_client_ip(request),
        schedule_email=lambda to_email, tok: enqueue_job(
            "send_password_reset_email_job",
            to_email,
            tok,
            background_tasks=background_tasks,
            fallback_fn=send_password_reset_email,
        ),
    )
    return MessageResponse(message="If your email is registered, you will receive a password reset link shortly.")


@router.post("/reset-password", response_model=MessageResponse)
@limiter.limit("5/minute")
def reset_password(
    request: Request,
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    """Complete password reset using single-use token. Revokes all refresh sessions."""
    auth_service.reset_password(
        db,
        raw_token=payload.token,
        new_password=payload.new_password,
        ip=get_client_ip(request),
    )
    return MessageResponse(message="Password reset successfully. Please log in with your new password.")


@router.post("/change-password", response_model=MessageResponse)
def change_password(
    request: Request,
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_restricted_user),
    db: Session = Depends(get_db),
):
    """Change password (for authenticated user or user with must_change_password)."""
    auth_service.change_password(
        db,
        user=current_user,
        old_password=payload.old_password,
        new_password=payload.new_password,
        ip=get_client_ip(request),
    )
    return MessageResponse(message="Password changed successfully")


@router.get("/me", response_model=UserRead)
def get_me(current_user: User = Depends(get_current_user)):
    """Return profile of current authenticated user, including linked person profile."""
    return current_user
