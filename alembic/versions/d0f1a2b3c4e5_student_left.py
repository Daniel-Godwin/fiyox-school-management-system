"""When and why a student left the school."""
from alembic import op
import sqlalchemy as sa

revision = "d0f1a2b3c4e5"
down_revision = "c9e0f1a2b3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("students", sa.Column("left_on", sa.Date()))
    op.add_column("students", sa.Column("left_reason", sa.String(200)))


def downgrade() -> None:
    with op.batch_alter_table("students") as b:
        b.drop_column("left_reason")
        b.drop_column("left_on")
