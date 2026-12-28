"""Numbered receipts frozen as issued, and the daily cash count.

* payments: receipt_no (1, 2, 3… per school, no gaps), receipt_code (what the QR
  code carries) and receipt_snapshot (the bill as it stood that moment).
  Existing payments are numbered in the order they were recorded; they have no
  snapshot, because how the bill stood back then was never kept.
* schools.receipt_count: the last number issued.
* cash_closings: the bursar's count for a day and who signed it.

On PostgreSQL the guard on payments now covers the receipt too.
"""
import secrets

from alembic import op
import sqlalchemy as sa

revision = "d5e6f7a8b9c1"
down_revision = "c4d5e6f7a8b0"
branch_labels = None
depends_on = None

ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
_NUMBERED = sa.text("receipt_no IS NOT NULL")
_CODED = sa.text("receipt_code IS NOT NULL")
_LIVE = sa.text("reopened_at IS NULL")

FIXED = """
    CREATE OR REPLACE FUNCTION fiyox_payment_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF (NEW.id, NEW.school_id, NEW.invoice_id, NEW.amount, NEW.reference, NEW.method,
          NEW.paid_at, NEW.received_by, NEW.created_at, NEW.created_by, NEW.reversal_of,
          NEW.note, NEW.deleted_at)
         IS DISTINCT FROM
         (OLD.id, OLD.school_id, OLD.invoice_id, OLD.amount, OLD.reference, OLD.method,
          OLD.paid_at, OLD.received_by, OLD.created_at, OLD.created_by, OLD.reversal_of,
          OLD.note, OLD.deleted_at)
         OR (OLD.reversed_at IS NOT NULL
             AND NEW.reversed_at IS DISTINCT FROM OLD.reversed_at){extra} THEN
        RAISE EXCEPTION 'A recorded payment cannot be changed. Cancel it and record it again';
      END IF;
      RETURN NEW;
    END $$"""
RECEIPT = """
         OR (OLD.receipt_no IS NOT NULL
             AND NEW.receipt_no IS DISTINCT FROM OLD.receipt_no)
         OR (OLD.receipt_code IS NOT NULL
             AND NEW.receipt_code IS DISTINCT FROM OLD.receipt_code)
         OR (OLD.receipt_snapshot IS NOT NULL
             AND NEW.receipt_snapshot::text IS DISTINCT FROM OLD.receipt_snapshot::text)"""


def upgrade() -> None:
    with op.batch_alter_table("payments") as b:
        b.add_column(sa.Column("receipt_no", sa.Integer()))
        b.add_column(sa.Column("receipt_code", sa.String(16)))
        b.add_column(sa.Column("receipt_snapshot", sa.JSON()))
    op.add_column("schools", sa.Column("receipt_count", sa.Integer(), nullable=False,
                                       server_default="0"))

    db = op.get_bind()
    count: dict[str, int] = {}
    for pid, school in db.execute(sa.text(
            "SELECT id, school_id FROM payments WHERE method <> 'credit' "
            "AND reversal_of IS NULL ORDER BY created_at, id")).all():
        count[school] = count.get(school, 0) + 1
        db.execute(sa.text("UPDATE payments SET receipt_no = :n, receipt_code = :c "
                           "WHERE id = :i"),
                   {"n": count[school], "i": pid,
                    "c": "".join(secrets.choice(ALPHABET) for _ in range(12))})
    for school, n in count.items():
        db.execute(sa.text("UPDATE schools SET receipt_count = :n WHERE id = :i"),
                   {"n": n, "i": school})

    op.create_index("uq_payment_receipt_no", "payments", ["school_id", "receipt_no"],
                    unique=True, postgresql_where=_NUMBERED, sqlite_where=_NUMBERED)
    op.create_index("uq_payment_receipt_code", "payments", ["receipt_code"],
                    unique=True, postgresql_where=_CODED, sqlite_where=_CODED)

    op.create_table(
        "cash_closings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("school_id", sa.String(36),
                  sa.ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("expected", sa.Numeric(14, 2), nullable=False),
        sa.Column("counted", sa.Numeric(14, 2), nullable=False),
        sa.Column("entries", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(300)),
        sa.Column("signed_by", sa.String(36)),
        sa.Column("signed_at", sa.DateTime(timezone=True)),
        sa.Column("reopened_by", sa.String(36)),
        sa.Column("reopened_at", sa.DateTime(timezone=True)),
        sa.Column("reopen_reason", sa.String(300)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(36)),
        sa.Column("updated_by", sa.String(36)),
    )
    op.create_index("uq_cash_closing_day", "cash_closings", ["school_id", "day"],
                    unique=True, postgresql_where=_LIVE, sqlite_where=_LIVE)
    if db.dialect.name == "postgresql":
        op.execute(FIXED.replace("{extra}", RECEIPT))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(FIXED.replace("{extra}", ""))
    op.drop_table("cash_closings")
    op.drop_index("uq_payment_receipt_code", table_name="payments")
    op.drop_index("uq_payment_receipt_no", table_name="payments")
    op.drop_column("schools", "receipt_count")
    with op.batch_alter_table("payments") as b:
        for c in ("receipt_snapshot", "receipt_code", "receipt_no"):
            b.drop_column(c)
