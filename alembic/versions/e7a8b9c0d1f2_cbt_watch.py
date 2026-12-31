"""CBT: warnings counted by kind, a lock the teacher opens, one device a sitting.

Only adds empty columns and one index. No row is changed.
"""
from alembic import op
import sqlalchemy as sa

revision = "e7a8b9c0d1f2"
down_revision = "d6f7a8b9c0e1"
branch_labels = None
depends_on = None

COUNTS = ("copy_count", "leave_count", "device_count")
KNOWN = sa.text("client_id IS NOT NULL")


def upgrade() -> None:
    with op.batch_alter_table("cbt_attempts") as t:
        for name in COUNTS:
            t.add_column(sa.Column(name, sa.Integer(), nullable=False, server_default="0"))
        t.add_column(sa.Column("locked_at", sa.DateTime(timezone=True)))
        t.add_column(sa.Column("device_id", sa.String(64)))
        t.add_column(sa.Column("last_ip", sa.String(64)))
    with op.batch_alter_table("cbt_violations") as t:
        t.add_column(sa.Column("client_id", sa.String(36)))
        t.add_column(sa.Column("happened_at", sa.DateTime(timezone=True)))
    op.create_index("uq_cbt_violation_client", "cbt_violations", ["attempt_id", "client_id"],
                    unique=True, postgresql_where=KNOWN, sqlite_where=KNOWN)


def downgrade() -> None:
    op.drop_index("uq_cbt_violation_client", table_name="cbt_violations")
    with op.batch_alter_table("cbt_violations") as t:
        t.drop_column("happened_at")
        t.drop_column("client_id")
    with op.batch_alter_table("cbt_attempts") as t:
        for name in ("last_ip", "device_id", "locked_at", *reversed(COUNTS)):
            t.drop_column(name)
