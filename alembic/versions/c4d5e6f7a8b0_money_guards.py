"""Exact money, and a ledger the database itself protects.

* Every money column becomes numeric(14,2) instead of a floating approximation.
* PostgreSQL refuses to delete a payment or an audit entry, to change what a
  payment says (amount, date, reference, bill, method, who received it), or to
  change an audit entry at all. Permanent erasure of a closed school sets
  fiyox.erasing for its own transaction only.

SQLite (tests, local) gets the column change; the guards are PostgreSQL's.
"""
from alembic import op
import sqlalchemy as sa

revision = "c4d5e6f7a8b0"
down_revision = "b3c4d5e6f7a9"
branch_labels = None
depends_on = None

MONEY = {
    "fee_structures": ["amount"], "invoices": ["amount", "discount"],
    "invoice_items": ["amount"], "payments": ["amount"], "expenses": ["amount"],
    "income_entries": ["amount"], "salary_structures": ["gross", "deduction"],
    "payroll_runs": ["total_net"], "payslips": ["gross", "deduction", "net"],
}


def _retype(new: str) -> None:
    pg = op.get_bind().dialect.name == "postgresql"
    for table, cols in MONEY.items():
        if pg:
            for c in cols:
                using = f"round({c}::numeric, 2)" if new == "numeric(14,2)" else f"{c}::{new}"
                op.execute(f"ALTER TABLE {table} ALTER COLUMN {c} TYPE {new} USING {using}")
        else:
            kind = sa.Numeric(14, 2) if new.startswith("numeric") else sa.Float()
            with op.batch_alter_table(table) as b:
                for c in cols:
                    b.alter_column(c, type_=kind)


def upgrade() -> None:
    _retype("numeric(14,2)")
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE FUNCTION fiyox_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF current_setting('fiyox.erasing', true) = 'on' THEN
            RETURN COALESCE(OLD, NEW);
          END IF;
          RAISE EXCEPTION '% is a permanent record: % is not allowed', TG_TABLE_NAME, TG_OP;
        END $$""")
    op.execute("""
        CREATE FUNCTION fiyox_payment_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF (NEW.id, NEW.school_id, NEW.invoice_id, NEW.amount, NEW.reference, NEW.method,
              NEW.paid_at, NEW.received_by, NEW.created_at, NEW.created_by, NEW.reversal_of,
              NEW.note, NEW.deleted_at)
             IS DISTINCT FROM
             (OLD.id, OLD.school_id, OLD.invoice_id, OLD.amount, OLD.reference, OLD.method,
              OLD.paid_at, OLD.received_by, OLD.created_at, OLD.created_by, OLD.reversal_of,
              OLD.note, OLD.deleted_at)
             OR (OLD.reversed_at IS NOT NULL
                 AND NEW.reversed_at IS DISTINCT FROM OLD.reversed_at) THEN
            RAISE EXCEPTION 'A recorded payment cannot be changed. Cancel it and record it again';
          END IF;
          RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER payments_no_delete BEFORE DELETE ON payments "
               "FOR EACH ROW EXECUTE FUNCTION fiyox_append_only()")
    op.execute("CREATE TRIGGER payments_fixed BEFORE UPDATE ON payments "
               "FOR EACH ROW EXECUTE FUNCTION fiyox_payment_fixed()")
    op.execute("CREATE TRIGGER audit_append_only BEFORE UPDATE OR DELETE ON audit_logs "
               "FOR EACH ROW EXECUTE FUNCTION fiyox_append_only()")
    for t in ("payments", "audit_logs"):
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION fiyox_append_only()")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for trigger, table in (("payments_no_delete", "payments"), ("payments_fixed", "payments"),
                               ("audit_append_only", "audit_logs"),
                               ("payments_no_truncate", "payments"),
                               ("audit_logs_no_truncate", "audit_logs")):
            op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute("DROP FUNCTION fiyox_payment_fixed()")
        op.execute("DROP FUNCTION fiyox_append_only()")
    _retype("double precision")
