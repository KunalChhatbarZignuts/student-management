"""drop_log_tables_moved_to_mongo

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-28 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS attendance_audit_history CASCADE")
    op.execute("DROP TABLE IF EXISTS holiday_audit_history CASCADE")
    op.execute("DROP TABLE IF EXISTS online_classroom_audit_logs CASCADE")
    op.execute("DROP TABLE IF EXISTS absence_notification_logs CASCADE")


def downgrade() -> None:
    pass
