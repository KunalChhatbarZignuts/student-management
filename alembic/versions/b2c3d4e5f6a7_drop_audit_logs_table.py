"""drop_audit_logs_table

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-28 18:13:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop audit_logs from PostgreSQL now that audit logs are stored in MongoDB."""
    op.execute("DROP TABLE IF EXISTS audit_logs CASCADE;")


def downgrade() -> None:
    """No-op downgrade (audit_logs moved to MongoDB)."""
    pass
