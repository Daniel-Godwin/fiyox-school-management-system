"""Per-school switch for AI-drafted report card comments.

Adds schools.ai_comments_enabled (default true, existing schools included).
Drafting a comment with AI sends a pupil's first name and results to an outside
company, so the platform owner can switch it off for any school.
"""
from alembic import op
import sqlalchemy as sa

revision = "a2b3c4d5e6f8"
down_revision = "847f00dcfecf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "schools",
        sa.Column("ai_comments_enabled", sa.Boolean(), nullable=False,
                  server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column("schools", "ai_comments_enabled")
