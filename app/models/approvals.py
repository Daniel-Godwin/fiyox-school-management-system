"""A request that a second person must decide before money changes."""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Money, TenantMixin, TimestampMixin, UUIDMixin

PAYMENT, EXPENSE, INCOME = "payment_cancel", "expense_cancel", "income_cancel"
DISCOUNT, PAYROLL = "discount", "payroll"
KINDS = (PAYMENT, EXPENSE, INCOME, DISCOUNT, PAYROLL)

APPROVED, DECLINED, WITHDRAWN = "approved", "declined", "withdrawn"


class Approval(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """`amount` is what was asked for: the money to cancel, the bill's new
    discount, or the payroll total. `decision` is empty while it waits."""
    __tablename__ = "approvals"
    __table_args__ = (
        # the rule, kept by the database as well as by the code
        CheckConstraint("decision IS NULL OR decision <> 'approved' "
                        "OR decided_by <> requested_by", name="ck_approval_second_person"),
        Index("uq_approval_waiting", "kind", "record_id", unique=True,
              postgresql_where=text("decision IS NULL"),
              sqlite_where=text("decision IS NULL")),
    )

    kind: Mapped[str] = mapped_column(String(20))
    record_id: Mapped[str] = mapped_column(String(36), index=True)
    amount: Mapped[float] = mapped_column(Money)
    reason: Mapped[str] = mapped_column(String(300))
    requested_by: Mapped[str] = mapped_column(String(36))
    decision: Mapped[str | None] = mapped_column(String(10))
    decided_by: Mapped[str | None] = mapped_column(String(36))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(300))
