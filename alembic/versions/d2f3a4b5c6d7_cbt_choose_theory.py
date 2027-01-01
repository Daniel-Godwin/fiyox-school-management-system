"""CBT: students answer any few of the theory questions.

Adds one column to tests and one to sittings. 0, the default, means all of them.
"""
from alembic import op
import sqlalchemy as sa

revision = "d2f3a4b5c6d7"
down_revision = "c1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("cbt_exams", "cbt_attempts"):
        with op.batch_alter_table(table) as t:
            t.add_column(sa.Column("theory_choose", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    for table in ("cbt_attempts", "cbt_exams"):
        with op.batch_alter_table(table) as t:
            t.drop_column("theory_choose")
