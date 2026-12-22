"""Two attendance sessions per day (morning/afternoon).

Adds attendance.morning_status and attendance.afternoon_status. Existing rows
are backfilled so each legacy whole-day status becomes both sessions (a full
day), preserving historical totals. The legacy `status` column is kept (now
nullable) and still written, so analytics/exports that read it keep working
until they move to the session columns.
"""
from alembic import op
import sqlalchemy as sa

revision = "f9a0b1c2d3e4"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attendance",
                  sa.Column("morning_status", sa.String(length=10), nullable=True))
    op.add_column("attendance",
                  sa.Column("afternoon_status", sa.String(length=10), nullable=True))

    # backfill: each existing day's single status becomes both sessions
    op.execute(
        "UPDATE attendance SET morning_status = status, afternoon_status = status "
        "WHERE morning_status IS NULL")
    # safety net for any row whose legacy status was null
    op.execute("UPDATE attendance SET morning_status = 'present' WHERE morning_status IS NULL")
    op.execute("UPDATE attendance SET afternoon_status = 'present' WHERE afternoon_status IS NULL")

    op.alter_column("attendance", "morning_status",
                    existing_type=sa.String(length=10),
                    nullable=False, server_default="present")
    op.alter_column("attendance", "afternoon_status",
                    existing_type=sa.String(length=10),
                    nullable=False, server_default="present")
    # sessions are now the source of truth; legacy status may be null going forward
    op.alter_column("attendance", "status",
                    existing_type=sa.String(length=10), nullable=True)


def downgrade() -> None:
    op.alter_column("attendance", "status",
                    existing_type=sa.String(length=10), nullable=False)
    op.drop_column("attendance", "afternoon_status")
    op.drop_column("attendance", "morning_status")
