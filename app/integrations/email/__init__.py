"""Email integration adapters and templates (Strategy + Factory pattern)."""

from app.integrations.email.service import (
    ConsoleEmailBackend,
    EmailBackend,
    SMTPEmailBackend,
    get_email_backend,
    send_invite_email,
    send_password_reset_email,
)

__all__ = [
    "EmailBackend",
    "ConsoleEmailBackend",
    "SMTPEmailBackend",
    "get_email_backend",
    "send_invite_email",
    "send_password_reset_email",
]
