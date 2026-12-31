"""CBT: approval before release, frozen papers, late answers.

Only adds empty columns and one index. No row is changed.
"""
from alembic import op
import sqlalchemy as sa

revision = "d6f7a8b9c0e1"
down_revision = "c5e6f7a8b9d0"
branch_labels = None
depends_on = None

EXAM = (
    ("scores_status", sa.String(10), {"nullable": False, "server_default": "open"}),
    ("extra_marks", sa.Float(), {"nullable": False, "server_default": "0"}),
    ("extra_reason", sa.String(300), {}),
    ("replace_typed", sa.Boolean(), {"nullable": False, "server_default": sa.false()}),
    ("scores_sent_by", sa.String(36), {}),
    ("scores_sent_at", sa.DateTime(timezone=True), {}),
    ("scores_decided_by", sa.String(36), {}),
    ("scores_decided_at", sa.DateTime(timezone=True), {}),
    ("scores_note", sa.String(300), {}),
)
ATTEMPT = (
    ("paper", sa.JSON(), {}),
    ("ended_by", sa.String(10), {}),
    ("late_answers", sa.JSON(), {}),
    ("late_at", sa.DateTime(timezone=True), {}),
    ("late_accepted", sa.Boolean(), {}),
)
LIVE = sa.text("deleted_at IS NULL AND component_id IS NOT NULL")


def upgrade() -> None:
    with op.batch_alter_table("cbt_exams") as t:
        for name, kind, more in EXAM:
            t.add_column(sa.Column(name, kind, **more))
    with op.batch_alter_table("cbt_attempts") as t:
        for name, kind, more in ATTEMPT:
            t.add_column(sa.Column(name, kind, **more))
    with op.batch_alter_table("score_entries") as t:
        t.add_column(sa.Column("cbt_exam_id", sa.String(36)))
        t.create_foreign_key("fk_score_entries_cbt_exam_id", "cbt_exams",
                             ["cbt_exam_id"], ["id"], ondelete="SET NULL")
    op.create_index("uq_cbt_exam_column", "cbt_exams",
                    ["school_id", "subject_id", "arm_id", "term_id", "component_id"],
                    unique=True, postgresql_where=LIVE, sqlite_where=LIVE)


def downgrade() -> None:
    op.drop_index("uq_cbt_exam_column", table_name="cbt_exams")
    with op.batch_alter_table("score_entries") as t:
        t.drop_constraint("fk_score_entries_cbt_exam_id", type_="foreignkey")
        t.drop_column("cbt_exam_id")
    for table, cols in (("cbt_attempts", ATTEMPT), ("cbt_exams", EXAM)):
        with op.batch_alter_table(table) as t:
            for name, _, _ in reversed(cols):
                t.drop_column(name)
