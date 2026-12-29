"""Audit logging service and query orchestration."""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog
from app.modules.audit.repository import AuditRepository
from app.modules.audit.schemas import AuditLogListResponse, AuditLogRead


def log_action(
    db: Session,
    *,
    action: str,
    entity_type: str,
    actor_user_id: uuid.UUID | None = None,
    entity_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditLog:
    """Record an immutable security and operational event in audit_logs table."""
    return AuditRepository.create_log(
        db,
        action=action,
        entity_type=entity_type,
        actor_user_id=actor_user_id,
        entity_id=entity_id,
        metadata=metadata,
        ip=ip,
        commit=True,
    )


def list_audit_logs(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 50,
    action: str | None = None,
    actor_email: str | None = None,
) -> AuditLogListResponse:
    """Retrieve paginated immutable security and admin action audit logs."""
    logs, total = AuditRepository.list_logs(
        db,
        skip=skip,
        limit=limit,
        action=action,
        actor_email=actor_email,
    )
    items = [
        AuditLogRead(
            id=log.id,
            actor_email=getattr(log, "actor_email", None)
            or (log.actor.email if getattr(log, "actor", None) else None),
            action=log.action,
            entity_type=log.entity_type,
            entity_id=log.entity_id,
            ip=log.ip,
            metadata=log.metadata_,
            created_at=log.created_at,
        )
        for log in logs
    ]
    return AuditLogListResponse(items=items, total=total, skip=skip, limit=limit)
