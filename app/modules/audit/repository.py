"""Database persistence operations for audit logs and atomic sequence counters."""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database.mongo import get_audit_collection
from app.modules.audit.counter_models import IdCounter
from app.modules.audit.models import AuditLog
from app.modules.users.models import User


class _MongoAuditDoc:
    """Lightweight adapter matching AuditLog attributes for AuditLogRead serialization."""

    def __init__(self, doc: dict[str, Any]) -> None:
        self.id = uuid.UUID(doc["id"])
        self.actor_user_id = uuid.UUID(doc["actor_user_id"]) if doc.get("actor_user_id") else None
        self.actor_email = doc.get("actor_email")
        self.action = doc["action"]
        self.entity_type = doc["entity_type"]
        self.entity_id = doc.get("entity_id")
        self.metadata_ = doc.get("metadata") or {}
        self.ip = doc.get("ip")
        self.created_at = doc["created_at"]


class AuditRepository:
    """Repository encapsulating AuditLog (MongoDB with PostgreSQL fallback) and IdCounter persistence."""

    @staticmethod
    def create_log(
        db: Session,
        *,
        action: str,
        entity_type: str,
        actor_user_id: uuid.UUID | None = None,
        entity_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        ip: str | None = None,
        commit: bool = True,
    ) -> AuditLog | _MongoAuditDoc:
        now = dt.datetime.now(dt.timezone.utc)
        col = get_audit_collection()
        if col is not None:
            actor_email = None
            if actor_user_id is not None:
                actor = db.get(User, actor_user_id)
                actor_email = actor.email if actor else None
            doc = {
                "id": str(uuid.uuid4()),
                "actor_user_id": str(actor_user_id) if actor_user_id else None,
                "actor_email": actor_email,
                "action": action,
                "entity_type": entity_type,
                "entity_id": str(entity_id) if entity_id else None,
                "metadata": metadata or {},
                "ip": ip,
                "created_at": now,
            }
            col.insert_one(doc)
            return _MongoAuditDoc(doc)

        entry = AuditLog(
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id else None,
            metadata_=metadata or {},
            ip=ip,
            created_at=now,
        )
        db.add(entry)
        if commit:
            db.commit()
        else:
            db.flush()
        return entry

    @staticmethod
    def list_logs(
        db: Session,
        *,
        skip: int = 0,
        limit: int = 50,
        action: str | None = None,
        actor_email: str | None = None,
    ) -> tuple[list[AuditLog | _MongoAuditDoc], int]:
        col = get_audit_collection()
        if col is not None:
            filt: dict[str, Any] = {}
            if action:
                filt["action"] = action
            if actor_email:
                filt["actor_email"] = {"$regex": actor_email.strip(), "$options": "i"}
            total = col.count_documents(filt)
            docs = list(col.find(filt).sort("created_at", -1).skip(skip).limit(limit))
            return [_MongoAuditDoc(d) for d in docs], total

        query = select(AuditLog).outerjoin(User, AuditLog.actor_user_id == User.id)
        if action:
            query = query.where(AuditLog.action == action)
        if actor_email:
            query = query.where(User.email.ilike(f"%{actor_email.strip()}%"))

        total_query = select(func.count()).select_from(query.subquery())
        total = db.execute(total_query).scalar_one()

        logs = (
            db.execute(query.order_by(AuditLog.created_at.desc()).offset(skip).limit(limit))
            .scalars()
            .all()
        )
        return list(logs), total

    @staticmethod
    def increment_counter(db: Session, counter_name: str) -> int:
        stmt = (
            insert(IdCounter)
            .values(name=counter_name, current_value=1)
            .on_conflict_do_update(
                index_elements=[IdCounter.name],
                set_={"current_value": IdCounter.current_value + 1},
            )
            .returning(IdCounter.current_value)
        )
        result = db.execute(stmt).scalar_one()
        db.flush()
        return result

    @staticmethod
    def get_counter(db: Session, counter_name: str) -> IdCounter | None:
        return db.get(IdCounter, counter_name)

    @staticmethod
    def init_counter_if_missing(db: Session, counter_name: str, initial_value: int) -> None:
        stmt = (
            insert(IdCounter)
            .values(name=counter_name, current_value=initial_value)
            .on_conflict_do_nothing(index_elements=[IdCounter.name])
        )
        db.execute(stmt)
        db.flush()
