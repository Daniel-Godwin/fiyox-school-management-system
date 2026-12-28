"""Money paid online, from the moment a parent presses Pay."""
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Money, TimestampMixin, UUIDMixin

STARTED = "started"      # at the checkout; nothing known yet
PAID = "paid"            # Paystack confirmed it
FAILED = "failed"        # Paystack says it did not go through
EXPIRED = "expired"      # never finished


class OnlinePayment(Base, UUIDMixin, TimestampMixin):
    """One checkout. school_id is empty only for money that names no school we
    know, which waits for the platform owner."""
    __tablename__ = "online_payments"

    school_id: Mapped[str | None] = mapped_column(
        ForeignKey("schools.id", ondelete="CASCADE"), index=True)
    invoice_id: Mapped[str | None] = mapped_column(ForeignKey("invoices.id"), index=True)
    payment_id: Mapped[str | None] = mapped_column(ForeignKey("payments.id"))
    started_by: Mapped[str | None] = mapped_column(String(36))
    reference: Mapped[str] = mapped_column(String(80), unique=True)
    mode: Mapped[str] = mapped_column(String(8))               # test | live
    subaccount: Mapped[str | None] = mapped_column(String(60)) # where it should settle
    amount: Mapped[float] = mapped_column(Money)               # what was asked for
    amount_paid: Mapped[float | None] = mapped_column(Money)   # what Paystack took
    fee: Mapped[float | None] = mapped_column(Money)
    channel: Mapped[str | None] = mapped_column(String(30))
    checkout_url: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default=STARTED, index=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # something a person must look at, and what they did about it
    problem: Mapped[str | None] = mapped_column(String(400))
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handled_by: Mapped[str | None] = mapped_column(String(36))
    handled_note: Mapped[str | None] = mapped_column(String(300))


class GatewayCheck(Base, UUIDMixin, TimestampMixin):
    """The nightly comparison with Paystack's own list, one row per day."""
    __tablename__ = "gateway_checks"

    day: Mapped[date] = mapped_column(Date)
    mode: Mapped[str] = mapped_column(String(8))
    transactions: Mapped[int] = mapped_column(Integer)
    total: Mapped[float] = mapped_column(Money)
    problems: Mapped[int] = mapped_column(Integer)
