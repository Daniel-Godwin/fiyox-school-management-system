"""Find one bill's payments, one parent's children and one class's students
without reading the whole table."""
from alembic import op

revision = "f2b3c4d5e6a7"
down_revision = "e1a2b3c4d5f6"
branch_labels = None
depends_on = None

INDEXES = (("ix_payments_invoice_id", "payments", ["invoice_id"]),
           ("ix_payments_school_day", "payments", ["school_id", "paid_at"]),
           ("ix_invoices_term_id", "invoices", ["term_id"]),
           ("ix_guardians_parent_user_id", "guardians", ["parent_user_id"]),
           ("ix_guardians_student_id", "guardians", ["student_id"]),
           ("ix_students_current_arm_id", "students", ["current_arm_id"]))


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns)


def downgrade() -> None:
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
