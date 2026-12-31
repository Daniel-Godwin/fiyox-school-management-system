"""Profile pictures. A new, empty table: nothing on file is touched."""
from alembic import op
import sqlalchemy as sa

revision = "b4d5e6f7a8c9"
down_revision = "a3c4d5e6f7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_photos",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("school_id", sa.String(36), sa.ForeignKey("schools.id", ondelete="CASCADE")),
        sa.Column("image", sa.LargeBinary(), nullable=False),
        sa.Column("mime", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(36)), sa.Column("updated_by", sa.String(36)),
    )
    op.create_index("ix_user_photos_school_id", "user_photos", ["school_id"])


def downgrade() -> None:
    op.drop_table("user_photos")
