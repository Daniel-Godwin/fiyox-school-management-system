"""CBT insights: the topic of a question written in a test.

Adds one column. Every question so far has no topic, which is its default.
"""
from alembic import op
import sqlalchemy as sa

revision = "c1e2f3a4b5c6"
down_revision = "b0d1e2f3a4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("cbt_questions") as t:
        t.add_column(sa.Column("topic", sa.String(120), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("cbt_questions") as t:
        t.drop_column("topic")
