"""Policy flag: rank nursery & primary pupils on report cards.

Adds schools.rank_nursery_primary (default true). When off, nursery and primary
report cards show grades and remarks but no competitive class position.
"""
from alembic import op
import sqlalchemy as sa

revision = "d8e9f0a1b2c3"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "schools",
        sa.Column("rank_nursery_primary", sa.Boolean(), nullable=False,
                  server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column("schools", "rank_nursery_primary")
