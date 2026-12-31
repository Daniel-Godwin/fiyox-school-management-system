"""Follow each school from first contact to permanent use.

Only adds empty columns to demo_requests. No row is changed.
"""
from alembic import op
import sqlalchemy as sa

revision = "c5e6f7a8b9d0"
down_revision = "b4d5e6f7a8c9"
branch_labels = None
depends_on = None

DATES = ("contacted_on", "training_on", "training_done_on", "pilot_started_on",
         "pilot_ends_on", "terms_agreed_on", "permanent_on")


def upgrade() -> None:
    # batch: SQLite cannot add a constraint to a table; PostgreSQL alters it in place
    with op.batch_alter_table("demo_requests") as t:
        for name in DATES:
            t.add_column(sa.Column(name, sa.Date()))
        t.add_column(sa.Column("notes", sa.Text()))
        t.add_column(sa.Column("checklist", sa.JSON()))
        t.add_column(sa.Column("school_id", sa.String(36)))
        t.create_foreign_key("fk_demo_requests_school_id", "schools",
                             ["school_id"], ["id"], ondelete="SET NULL")
        t.create_unique_constraint("uq_demo_requests_school_id", ["school_id"])


def downgrade() -> None:
    with op.batch_alter_table("demo_requests") as t:
        t.drop_constraint("uq_demo_requests_school_id", type_="unique")
        t.drop_constraint("fk_demo_requests_school_id", type_="foreignkey")
        for name in ("school_id", "checklist", "notes", *reversed(DATES)):
            t.drop_column(name)
