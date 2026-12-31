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
    for name in DATES:
        op.add_column("demo_requests", sa.Column(name, sa.Date()))
    op.add_column("demo_requests", sa.Column("notes", sa.Text()))
    op.add_column("demo_requests", sa.Column("checklist", sa.JSON()))
    op.add_column("demo_requests", sa.Column("school_id", sa.String(36)))
    op.create_foreign_key("fk_demo_requests_school_id", "demo_requests", "schools",
                          ["school_id"], ["id"], ondelete="SET NULL")
    op.create_unique_constraint("uq_demo_requests_school_id", "demo_requests", ["school_id"])


def downgrade() -> None:
    op.drop_constraint("uq_demo_requests_school_id", "demo_requests", type_="unique")
    op.drop_constraint("fk_demo_requests_school_id", "demo_requests", type_="foreignkey")
    for name in ("school_id", "checklist", "notes", *reversed(DATES)):
        op.drop_column("demo_requests", name)
