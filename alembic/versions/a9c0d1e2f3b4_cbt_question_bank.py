"""CBT question bank: class level, term, and a picture for a question.

Adds empty columns and one empty table. No row is changed.
"""
from alembic import op
import sqlalchemy as sa

revision = "a9c0d1e2f3b4"
down_revision = "f8b9c0d1e2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cbt_images",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("school_id", sa.String(36),
                  sa.ForeignKey("schools.id", ondelete="CASCADE"), nullable=False),
        sa.Column("image", sa.LargeBinary(), nullable=False),
        sa.Column("mime", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(36)),
        sa.Column("updated_by", sa.String(36)),
    )
    op.create_index("ix_cbt_images_school_id", "cbt_images", ["school_id"])
    with op.batch_alter_table("cbt_questions") as t:
        t.add_column(sa.Column("image_id", sa.String(36)))
        t.create_foreign_key("fk_cbt_questions_image_id", "cbt_images", ["image_id"], ["id"],
                             ondelete="SET NULL")
    with op.batch_alter_table("cbt_bank_questions") as t:
        t.add_column(sa.Column("image_id", sa.String(36)))
        t.add_column(sa.Column("class_id", sa.String(36)))
        t.add_column(sa.Column("term_name", sa.String(10)))
        t.create_foreign_key("fk_cbt_bank_questions_image_id", "cbt_images", ["image_id"], ["id"],
                             ondelete="SET NULL")
        t.create_foreign_key("fk_cbt_bank_questions_class_id", "school_classes", ["class_id"],
                             ["id"], ondelete="SET NULL")
    with op.batch_alter_table("cbt_exams") as t:
        t.add_column(sa.Column("pool_topics", sa.JSON()))
        t.add_column(sa.Column("pool_term", sa.String(10)))


def downgrade() -> None:
    with op.batch_alter_table("cbt_exams") as t:
        t.drop_column("pool_term")
        t.drop_column("pool_topics")
    with op.batch_alter_table("cbt_bank_questions") as t:
        t.drop_constraint("fk_cbt_bank_questions_class_id", type_="foreignkey")
        t.drop_constraint("fk_cbt_bank_questions_image_id", type_="foreignkey")
        for name in ("term_name", "class_id", "image_id"):
            t.drop_column(name)
    with op.batch_alter_table("cbt_questions") as t:
        t.drop_constraint("fk_cbt_questions_image_id", type_="foreignkey")
        t.drop_column("image_id")
    op.drop_table("cbt_images")
