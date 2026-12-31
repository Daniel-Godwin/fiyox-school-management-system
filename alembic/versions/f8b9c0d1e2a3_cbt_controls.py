"""CBT: a PIN to start, and extra time or a later start for chosen students.

Adds one empty column and one empty table. No row is changed.
"""
from alembic import op
import sqlalchemy as sa

revision = "f8b9c0d1e2a3"
down_revision = "e7a8b9c0d1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("cbt_exams") as t:
        t.add_column(sa.Column("pin", sa.String(6)))
    op.create_table(
        "cbt_allowances",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("school_id", sa.String(36),
                  sa.ForeignKey("schools.id", ondelete="CASCADE"), nullable=False),
        sa.Column("exam_id", sa.String(36),
                  sa.ForeignKey("cbt_exams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", sa.String(36),
                  sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=False),
        sa.Column("extra_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("extra_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("start_until", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.String(200), nullable=False, server_default=""),
        sa.Column("pin_tries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pin_wait_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(36)),
        sa.Column("updated_by", sa.String(36)),
        sa.UniqueConstraint("exam_id", "student_id", name="uq_cbt_allowance"),
    )
    op.create_index("ix_cbt_allowances_school_id", "cbt_allowances", ["school_id"])
    op.create_index("ix_cbt_allowances_student_id", "cbt_allowances", ["student_id"])


def downgrade() -> None:
    op.drop_table("cbt_allowances")
    with op.batch_alter_table("cbt_exams") as t:
        t.drop_column("pin")
