"""Two attendance sessions per day (morning/afternoon).

Adds attendance.morning_status and attendance.afternoon_status. Existing rows
are backfilled so each legacy whole-day status becomes both sessions (a full
day), preserving historical totals. The legacy `status` column is kept (now
nullable) and still written, so analytics/exports that read it keep working
until they move to the session columns.

Column alters are wrapped in batch_alter_table so the migration applies on
SQLite (used by CI's migration check) as well as Postgres (production).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f9a0b1c2d3e4"
down_revision: Union[str, None] = "d8e9f0a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ADD COLUMN ... NOT NULL DEFAULT is supported directly on both SQLite and
    # Postgres, so existing rows are seeded 'present' here, then corrected below.
    op.add_column("attendance", sa.Column(
        "morning_status", sa.String(length=10), nullable=False,
        server_default="present"))
    op.add_column("attendance", sa.Column(
        "afternoon_status", sa.String(length=10), nullable=False,
        server_default="present"))

    # backfill: each existing day's single status becomes both sessions
    op.execute(
        "UPDATE attendance SET morning_status = status, afternoon_status = status "
        "WHERE status IS NOT NULL")

    # sessions are now the source of truth; legacy status may be null going forward
    with op.batch_alter_table("attendance", schema=None) as batch_op:
        batch_op.alter_column("status", existing_type=sa.String(length=10),
                              existing_nullable=False, nullable=True)


def downgrade() -> None:
    with op.batch_alter_table("attendance", schema=None) as batch_op:
        batch_op.alter_column("status", existing_type=sa.String(length=10),
                              existing_nullable=True, nullable=False)
        batch_op.drop_column("afternoon_status")
        batch_op.drop_column("morning_status")
