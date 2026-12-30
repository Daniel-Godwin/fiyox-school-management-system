"""Scholarships: approved once, taken off every new bill until they end."""
from alembic import op
import sqlalchemy as sa

revision = "e1a2b3c4d5f6"
down_revision = "d0f1a2b3c4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scholarships",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("school_id", sa.String(36),
                  sa.ForeignKey("schools.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", sa.String(36), sa.ForeignKey("students.id"), nullable=False),
        sa.Column("percent", sa.Integer()),
        sa.Column("amount", sa.Numeric(14, 2)),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("requested_by", sa.String(36), nullable=False),
        sa.Column("approved_by", sa.String(36), nullable=False),
        sa.Column("stopped_at", sa.DateTime(timezone=True)),
        sa.Column("stopped_by", sa.String(36)),
        sa.Column("stop_reason", sa.String(300)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(36)), sa.Column("updated_by", sa.String(36)),
        sa.CheckConstraint("(percent IS NULL) <> (amount IS NULL)", name="ck_scholarship_one_kind"),
    )
    op.create_index("ix_scholarships_school_id", "scholarships", ["school_id"])
    op.create_index("uq_scholarship_standing", "scholarships", ["student_id"], unique=True,
                    postgresql_where=sa.text("stopped_at IS NULL"),
                    sqlite_where=sa.text("stopped_at IS NULL"))
    # which scholarship a bill's discount came from; empty for any other discount
    op.add_column("invoices", sa.Column("scholarship_id", sa.String(36)))


def downgrade() -> None:
    op.execute("DELETE FROM approvals WHERE kind = 'scholarship'")
    with op.batch_alter_table("invoices") as b:
        b.drop_column("scholarship_id")
    op.drop_table("scholarships")
