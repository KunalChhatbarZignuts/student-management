from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.constants import UserRole
from app.dependencies import get_db, require_roles
from app.modules.audit import service as audit_service
from app.modules.audit.schemas import AuditLogListResponse
from app.modules.users.models import User

router = APIRouter(prefix="/admin/audit-logs", tags=["Admin - Audit Logs"])


@router.get("", response_model=AuditLogListResponse)
def get_audit_logs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    action: str | None = Query(None, description="Filter by event action"),
    actor_email: str | None = Query(None, description="Search by actor user email"),
    current_user: User = Depends(require_roles(UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Retrieve immutable security and admin action audit logs."""
    return audit_service.list_audit_logs(
        db,
        skip=skip,
        limit=limit,
        action=action,
        actor_email=actor_email,
    )
