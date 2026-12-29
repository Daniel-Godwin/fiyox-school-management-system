"""The proprietor's morning summary: on or off, and the last day it covered."""
from alembic import op
import sqlalchemy as sa

revision = "b8d9e0f1a2c3"
down_revision = "a7c8d9e0f1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("schools", sa.Column("daily_summary_enabled", sa.Boolean(),
                                       nullable=False, server_default=sa.true()))
    op.add_column("schools", sa.Column("daily_summary_day", sa.Date()))


def downgrade() -> None:
    with op.batch_alter_table("schools") as b:
        b.drop_column("daily_summary_day")
        b.drop_column("daily_summary_enabled")
