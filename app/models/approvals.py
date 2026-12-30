"""A request that a second person must decide before money changes."""
from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, DateTime, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Money, TenantMixin, TimestampMixin, UUIDMixin

PAYMENT, EXPENSE, INCOME = "payment_cancel", "expense_cancel", "income_cancel"
DISCOUNT, PAYROLL, EXTRA_TIME = "discount", "payroll", "extra_time"
SCHOLARSHIP = "scholarship"          # record_id is the student
KINDS = (PAYMENT, EXPENSE, INCOME, DISCOUNT, PAYROLL, EXTRA_TIME, SCHOLARSHIP)

APPROVED, DECLINED, WITHDRAWN = "approved", "declined", "withdrawn"


class Approval(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """`amount` is what was asked for: the money to cancel, the bill's new
    discount, the payroll total, what is owed on a bill given extra time,
    or a scholarship's fixed amount (0 when it is a share of the bill). `decision` is empty while it waits."""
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
    plan: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))     # the dates, or the scholarship
    reason: Mapped[str] = mapped_column(String(300))
    requested_by: Mapped[str] = mapped_column(String(36))
    decision: Mapped[str | None] = mapped_column(String(10))
    decided_by: Mapped[str | None] = mapped_column(String(36))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(300))
