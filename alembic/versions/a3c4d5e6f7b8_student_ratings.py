"""Character and skill ratings in a table of their own, so computing results can
never remove them. Every rating on file is copied; nothing is deleted."""
from datetime import datetime, timezone
import uuid

from alembic import op
import sqlalchemy as sa

revision = "a3c4d5e6f7b8"
down_revision = "f2b3c4d5e6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    new = op.create_table(
        "student_ratings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("school_id", sa.String(36),
                  sa.ForeignKey("schools.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", sa.String(36), sa.ForeignKey("students.id"), nullable=False),
        sa.Column("term_id", sa.String(36), sa.ForeignKey("terms.id"), nullable=False),
        sa.Column("affective", sa.JSON(), nullable=False),
        sa.Column("psychomotor", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(36)), sa.Column("updated_by", sa.String(36)),
        sa.UniqueConstraint("student_id", "term_id", name="uq_student_rating"),
    )
    op.create_index("ix_student_ratings_school_id", "student_ratings", ["school_id"])

    old = sa.table("term_results", *(sa.column(c) for c in ("school_id", "student_id", "term_id")),
                   sa.column("affective", sa.JSON), sa.column("psychomotor", sa.JSON))
    now = datetime.now(timezone.utc)
    rows = [{"id": str(uuid.uuid4()), "school_id": r.school_id, "student_id": r.student_id,
             "term_id": r.term_id, "affective": r.affective or {},
             "psychomotor": r.psychomotor or {}, "created_at": now, "updated_at": now}
            for r in op.get_bind().execute(sa.select(old)).all() if r.affective or r.psychomotor]
    if rows:
        op.bulk_insert(new, rows)


def downgrade() -> None:
    op.drop_table("student_ratings")
