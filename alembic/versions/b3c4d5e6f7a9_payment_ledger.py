"""Payments become a ledger: cancelled by an opposite entry, never deleted.

* payments: who asked to cancel and why, when and by whom it was cancelled, the
  link from the opposite entry back to the original, and a note.
* One bank transfer may pay for several children, so a reference is unique per
  bill instead of per school, and a cancelled payment frees its reference for
  the corrected entry.
* expenses and income_entries: the reason an entry was cancelled.

Everything is added empty; no existing row is changed.
"""
from alembic import op
import sqlalchemy as sa

revision = "b3c4d5e6f7a9"
down_revision = "a2b3c4d5e6f8"
branch_labels = None
depends_on = None

_LIVE = sa.text("reversed_at IS NULL")
_REVERSAL = sa.text("reversal_of IS NOT NULL")


def upgrade() -> None:
    with op.batch_alter_table("payments") as b:
        b.add_column(sa.Column("note", sa.String(300)))
        b.add_column(sa.Column("reversal_of", sa.String(36)))
        b.add_column(sa.Column("reversed_at", sa.DateTime(timezone=True)))
        b.add_column(sa.Column("reversed_by", sa.String(36)))
        b.add_column(sa.Column("cancel_requested_at", sa.DateTime(timezone=True)))
        b.add_column(sa.Column("cancel_requested_by", sa.String(36)))
        b.add_column(sa.Column("cancel_reason", sa.String(300)))
        b.drop_constraint("uq_payment_reference", type_="unique")
    op.create_index("uq_payment_live_reference", "payments",
                    ["school_id", "invoice_id", "reference"], unique=True,
                    postgresql_where=_LIVE, sqlite_where=_LIVE)
    op.create_index("uq_payment_reversal_of", "payments", ["reversal_of"], unique=True,
                    postgresql_where=_REVERSAL, sqlite_where=_REVERSAL)
    op.add_column("expenses", sa.Column("cancel_reason", sa.String(300)))
    op.add_column("income_entries", sa.Column("cancel_reason", sa.String(300)))


def downgrade() -> None:
    op.drop_column("income_entries", "cancel_reason")
    op.drop_column("expenses", "cancel_reason")
    op.drop_index("uq_payment_reversal_of", table_name="payments")
    op.drop_index("uq_payment_live_reference", table_name="payments")
    with op.batch_alter_table("payments") as b:
        b.create_unique_constraint("uq_payment_reference", ["school_id", "reference"])
        for c in ("cancel_reason", "cancel_requested_by", "cancel_requested_at",
                  "reversed_by", "reversed_at", "reversal_of", "note"):
            b.drop_column(c)
