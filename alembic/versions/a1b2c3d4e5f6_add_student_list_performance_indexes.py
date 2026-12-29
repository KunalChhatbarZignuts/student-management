"""add_student_list_performance_indexes

Revision ID: a1b2c3d4e5f6
Revises: 09392ae07224
Create Date: 2026-12-02 13:11:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "09392ae07224"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create non-destructive B-tree and optional pg_trgm indexes for paginated listings."""
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_students_status_created_at "
        "ON students (status, created_at DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_students_grade_section_created_at "
        "ON students (current_grade_id, current_section_id, created_at DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_users_role_status_created_at "
        "ON users (role, status, created_at DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_parents_created_at "
        "ON parents (created_at DESC);"
    )

    # Enable trigram GIN indexes for %search% ILIKE queries when extension privileges allow.
    op.execute(
        """
        DO $$
        BEGIN
            CREATE EXTENSION IF NOT EXISTS pg_trgm;
            CREATE INDEX IF NOT EXISTS ix_students_first_name_trgm ON students USING gin (first_name gin_trgm_ops);
            CREATE INDEX IF NOT EXISTS ix_students_last_name_trgm ON students USING gin (last_name gin_trgm_ops);
            CREATE INDEX IF NOT EXISTS ix_students_code_trgm ON students USING gin (student_code gin_trgm_ops);
            CREATE INDEX IF NOT EXISTS ix_students_enrollment_trgm ON students USING gin (enrollment_number gin_trgm_ops);
        EXCEPTION
            WHEN insufficient_privilege OR undefined_file THEN
                RAISE NOTICE 'Skipping pg_trgm indexes due to environment permissions';
        END
        $$;
        """
    )


def downgrade() -> None:
    """Drop performance indexes without altering tables or data."""
    op.execute("DROP INDEX IF EXISTS ix_students_enrollment_trgm;")
    op.execute("DROP INDEX IF EXISTS ix_students_code_trgm;")
    op.execute("DROP INDEX IF EXISTS ix_students_last_name_trgm;")
    op.execute("DROP INDEX IF EXISTS ix_students_first_name_trgm;")
    op.execute("DROP INDEX IF EXISTS ix_parents_created_at;")
    op.execute("DROP INDEX IF EXISTS ix_users_role_status_created_at;")
    op.execute("DROP INDEX IF EXISTS ix_students_grade_section_created_at;")
    op.execute("DROP INDEX IF EXISTS ix_students_status_created_at;")
