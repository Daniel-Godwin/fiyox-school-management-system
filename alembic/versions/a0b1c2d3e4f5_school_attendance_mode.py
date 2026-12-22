"""School setting: default roll-call mode (full_day / split).

Adds schools.attendance_mode, defaulting to 'full_day' (one call sets both
the morning and afternoon sessions). A school can switch to 'split' to take
two separate roll calls per day.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a0b1c2d3e4f5"
down_revision: Union[str, None] = "f9a0b1c2d3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("schools", sa.Column(
        "attendance_mode", sa.String(length=10), nullable=False,
        server_default="full_day"))


def downgrade() -> None:
    with op.batch_alter_table("schools", schema=None) as batch_op:
        batch_op.drop_column("attendance_mode")
