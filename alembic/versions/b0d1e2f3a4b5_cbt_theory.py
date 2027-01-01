"""CBT theory questions: how many written answers of a sitting are left to mark.

Adds one column. Every sitting so far has none, which is its default.
"""
from alembic import op
import sqlalchemy as sa

revision = "b0d1e2f3a4b5"
down_revision = "a9c0d1e2f3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("cbt_attempts") as t:
        t.add_column(sa.Column("to_mark", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("cbt_attempts") as t:
        t.drop_column("to_mark")
