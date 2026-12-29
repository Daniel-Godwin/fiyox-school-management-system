"""When fees are due: a term's dates, and extra time agreed with one family."""
from alembic import op
import sqlalchemy as sa

revision = "c9e0f1a2b3d4"
down_revision = "b8d9e0f1a2c3"
branch_labels = None
depends_on = None

COLUMNS = (("terms", "fee_plan"), ("invoices", "agreement"), ("approvals", "plan"))


def upgrade() -> None:
    for table, column in COLUMNS:
        op.add_column(table, sa.Column(column, sa.JSON()))


def downgrade() -> None:
    # extra time has no meaning without its dates
    op.execute("DELETE FROM approvals WHERE kind = 'extra_time'")
    for table, column in reversed(COLUMNS):
        with op.batch_alter_table(table) as b:
            b.drop_column(column)
