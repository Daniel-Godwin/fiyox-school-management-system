"""Online payments: every checkout kept, settled to the school's own account.

* schools: the Paystack subaccount the school's money settles into. Only the
  bank's name and the last four digits are kept, never the account number.
* online_payments: one row per checkout, and what became of it.
* gateway_checks: the nightly comparison with Paystack.
* payments.refund_of: a refund is its own entry, pointing at what it returns.

Online payment is switched off for every school that has no account connected,
which today is all of them.
"""
from alembic import op
import sqlalchemy as sa

revision = "e6f7a8b9c0d2"
down_revision = "d5e6f7a8b9c1"
branch_labels = None
depends_on = None

FIXED = """
    CREATE OR REPLACE FUNCTION fiyox_payment_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF (NEW.id, NEW.school_id, NEW.invoice_id, NEW.amount, NEW.reference, NEW.method,
          NEW.paid_at, NEW.received_by, NEW.created_at, NEW.created_by, NEW.reversal_of,
          NEW.note, NEW.deleted_at{new})
         IS DISTINCT FROM
         (OLD.id, OLD.school_id, OLD.invoice_id, OLD.amount, OLD.reference, OLD.method,
          OLD.paid_at, OLD.received_by, OLD.created_at, OLD.created_by, OLD.reversal_of,
          OLD.note, OLD.deleted_at{old})
         OR (OLD.reversed_at IS NOT NULL
             AND NEW.reversed_at IS DISTINCT FROM OLD.reversed_at)
         OR (OLD.receipt_no IS NOT NULL
             AND NEW.receipt_no IS DISTINCT FROM OLD.receipt_no)
         OR (OLD.receipt_code IS NOT NULL
             AND NEW.receipt_code IS DISTINCT FROM OLD.receipt_code)
         OR (OLD.receipt_snapshot IS NOT NULL
             AND NEW.receipt_snapshot::text IS DISTINCT FROM OLD.receipt_snapshot::text) THEN
        RAISE EXCEPTION 'A recorded payment cannot be changed. Cancel it and record it again';
      END IF;
      RETURN NEW;
    END $$"""


def _stamps() -> list[sa.Column]:
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True)),
            sa.Column("created_by", sa.String(36)), sa.Column("updated_by", sa.String(36))]


def upgrade() -> None:
    with op.batch_alter_table("schools") as b:
        b.add_column(sa.Column("paystack_subaccount", sa.String(60)))
        b.add_column(sa.Column("paystack_mode", sa.String(8)))
        b.add_column(sa.Column("paystack_name", sa.String(200)))
        b.add_column(sa.Column("paystack_bank", sa.String(120)))
        b.add_column(sa.Column("paystack_last4", sa.String(4)))
        b.add_column(sa.Column("paystack_bearer", sa.String(12), nullable=False,
                               server_default="subaccount"))
    op.execute("UPDATE schools SET online_payments_enabled = false")
    op.add_column("payments", sa.Column("refund_of", sa.String(36)))

    op.create_table(
        "online_payments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("school_id", sa.String(36), sa.ForeignKey("schools.id", ondelete="CASCADE")),
        sa.Column("invoice_id", sa.String(36), sa.ForeignKey("invoices.id")),
        sa.Column("payment_id", sa.String(36), sa.ForeignKey("payments.id")),
        sa.Column("started_by", sa.String(36)),
        sa.Column("reference", sa.String(80), nullable=False, unique=True),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("subaccount", sa.String(60)),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("amount_paid", sa.Numeric(14, 2)),
        sa.Column("fee", sa.Numeric(14, 2)),
        sa.Column("channel", sa.String(30)),
        sa.Column("checkout_url", sa.String(300)),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True)),
        sa.Column("problem", sa.String(400)),
        sa.Column("alerted_at", sa.DateTime(timezone=True)),
        sa.Column("handled_at", sa.DateTime(timezone=True)),
        sa.Column("handled_by", sa.String(36)),
        sa.Column("handled_note", sa.String(300)),
        *_stamps())
    for c in ("school_id", "invoice_id", "status"):
        op.create_index(f"ix_online_payments_{c}", "online_payments", [c])
    op.create_table(
        "gateway_checks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("transactions", sa.Integer(), nullable=False),
        sa.Column("total", sa.Numeric(14, 2), nullable=False),
        sa.Column("problems", sa.Integer(), nullable=False),
        *_stamps())
    if op.get_bind().dialect.name == "postgresql":
        op.execute(FIXED.replace("{new}", ", NEW.refund_of").replace("{old}", ", OLD.refund_of"))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(FIXED.replace("{new}", "").replace("{old}", ""))
    op.drop_table("gateway_checks")
    op.drop_table("online_payments")
    op.drop_column("payments", "refund_of")
    with op.batch_alter_table("schools") as b:
        for c in ("paystack_bearer", "paystack_last4", "paystack_bank", "paystack_name",
                  "paystack_mode", "paystack_subaccount"):
            b.drop_column(c)
