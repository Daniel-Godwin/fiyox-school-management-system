"""A second person decides: cancellations, discounts and payroll.

Requests a bursar had already made to cancel a payment are carried over.
"""
import uuid

from alembic import op
import sqlalchemy as sa

revision = "a7c8d9e0f1b2"
down_revision = "e6f7a8b9c0d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    t = op.create_table(
        "approvals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("school_id", sa.String(36),
                  sa.ForeignKey("schools.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("record_id", sa.String(36), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("requested_by", sa.String(36), nullable=False),
        sa.Column("decision", sa.String(10)),
        sa.Column("decided_by", sa.String(36)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.String(300)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(36)), sa.Column("updated_by", sa.String(36)),
        sa.CheckConstraint("decision IS NULL OR decision <> 'approved' "
                           "OR decided_by <> requested_by", name="ck_approval_second_person"))
    op.create_index("ix_approvals_school_id", "approvals", ["school_id"])
    op.create_index("ix_approvals_record_id", "approvals", ["record_id"])
    op.create_index("uq_approval_waiting", "approvals", ["kind", "record_id"], unique=True,
                    postgresql_where=sa.text("decision IS NULL"),
                    sqlite_where=sa.text("decision IS NULL"))

    pay = sa.table("payments", *(sa.column(c) for c in (
        "id", "school_id", "cancel_reason", "cancel_requested_by")),
        sa.column("amount", sa.Numeric(14, 2)),
        *(sa.column(c, sa.DateTime(timezone=True)) for c in (
            "cancel_requested_at", "reversed_at", "deleted_at")))
    waiting = op.get_bind().execute(sa.select(
        pay.c.id, pay.c.school_id, pay.c.amount, pay.c.cancel_reason,
        pay.c.cancel_requested_by, pay.c.cancel_requested_at).where(
            pay.c.cancel_requested_at.is_not(None), pay.c.cancel_requested_by.is_not(None),
            pay.c.reversed_at.is_(None), pay.c.deleted_at.is_(None))).all()
    if waiting:
        op.bulk_insert(t, [{
            "id": str(uuid.uuid4()), "school_id": p.school_id, "kind": "payment_cancel",
            "record_id": p.id, "amount": p.amount, "reason": p.cancel_reason or "Not given",
            "requested_by": p.cancel_requested_by, "created_by": p.cancel_requested_by,
            "created_at": p.cancel_requested_at, "updated_at": p.cancel_requested_at,
        } for p in waiting])


def downgrade() -> None:
    op.drop_table("approvals")
