from pydantic import BaseModel, EmailStr, Field

from app.modules.users.schemas import UserRead
from app.shared.response import MessageResponse


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    must_change_password: bool = False
    temp_token: str | None = None
    user: UserRead | None = None


class LoginRequest(BaseModel):
    identifier: str = Field(..., description="Email, Student Code, or Employee Code")
    password: str = Field(..., min_length=1)


class AcceptInviteRequest(BaseModel):
    token: str = Field(..., min_length=10)
    new_password: str = Field(..., min_length=10)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=10)
    new_password: str = Field(..., min_length=10)


class ChangePasswordRequest(BaseModel):
    old_password: str | None = None
    new_password: str = Field(..., min_length=10)


class RefreshTokenRequest(BaseModel):
    refresh_token: str | None = None


__all__ = [
    "TokenResponse",
    "LoginRequest",
    "AcceptInviteRequest",
    "ForgotPasswordRequest",
    "ResetPasswordRequest",
    "ChangePasswordRequest",
    "RefreshTokenRequest",
    "MessageResponse",
]
