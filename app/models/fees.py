"""Finance module — two rules keep this correct:

1. An invoice's balance is always derived: amount - discount - sum(payments).
   We never store a mutable 'balance' that can drift out of sync.
2. Payments are idempotent by reference on a bill: replaying a webhook or a
   double-click can never record money twice.
3. Payments are a ledger. A mistake is cancelled by an opposite entry; the
   original stays. See services/payments.py.
"""
import enum
from datetime import date, datetime
from sqlalchemy import (
    JSON, Date, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, Money, UUIDMixin, TimestampMixin, TenantMixin


class InvoiceStatus(str, enum.Enum):
    UNPAID = "unpaid"
    PART_PAID = "part_paid"
    PAID = "paid"


class PaymentMethod(str, enum.Enum):
    CASH = "cash"
    TRANSFER = "transfer"
    POS = "pos"
    PAYSTACK = "paystack"
    FLUTTERWAVE = "flutterwave"
    CREDIT = "credit"      # money moved between a student's own bills, by Fiyox


class FeeCategory(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """e.g. School Fees, Exam Fees, Sports, Transport, Hostel."""
    __tablename__ = "fee_categories"

    name: Mapped[str] = mapped_column(String(100))


class FeeStructure(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """What a given class pays for a given category in a given term."""
    __tablename__ = "fee_structures"
    __table_args__ = (
        UniqueConstraint("class_id", "term_id", "category_id",
                         name="uq_fee_structure"),
    )

    class_id: Mapped[str] = mapped_column(ForeignKey("school_classes.id"))
    term_id: Mapped[str] = mapped_column(ForeignKey("terms.id"))
    category_id: Mapped[str] = mapped_column(ForeignKey("fee_categories.id"))
    amount: Mapped[float] = mapped_column(Money, default=0.0)


class Invoice(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """One bill per student per term (sum of the class's fee structures)."""
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("student_id", "term_id", name="uq_invoice_student_term"),
        UniqueConstraint("school_id", "invoice_number", name="uq_invoice_number"),
    )

    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    term_id: Mapped[str] = mapped_column(ForeignKey("terms.id"), index=True)
    invoice_number: Mapped[str] = mapped_column(String(40))
    amount: Mapped[float] = mapped_column(Money, default=0.0)
    discount: Mapped[float] = mapped_column(Money, default=0.0)
    # the scholarship its discount came from (services/scholarships.py), if any
    scholarship_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[InvoiceStatus] = mapped_column(String(12), default=InvoiceStatus.UNPAID)
    due_date: Mapped[date | None] = mapped_column(Date)
    # extra time agreed with this family, instead of the term's dates (services/due.py)
    agreement: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))


class InvoiceItem(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """One line of an invoice: "Tuition — 30,000".

    The category NAME is copied here, not just referenced, and the amount is
    frozen at generation time. A school that renames "PTA Levy" or deletes a
    category next session must not silently rewrite what a parent was billed
    and paid last term — a receipt is evidence, and evidence does not change.
    """
    __tablename__ = "invoice_items"

    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    category_id: Mapped[str | None] = mapped_column(ForeignKey("fee_categories.id"))
    category_name: Mapped[str] = mapped_column(String(100))
    amount: Mapped[float] = mapped_column(Money, default=0.0)


class Payment(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """A received payment against an invoice. reference is the idempotency key.

    One transfer may cover several children, so the same reference can appear on
    different bills, but only once on each while it stands."""
    __tablename__ = "payments"
    __table_args__ = (
        Index("uq_payment_live_reference", "school_id", "invoice_id", "reference",
              unique=True, postgresql_where=text("reversed_at IS NULL"),
              sqlite_where=text("reversed_at IS NULL")),
        Index("ix_payments_school_day", "school_id", "paid_at"),
        Index("uq_payment_reversal_of", "reversal_of", unique=True,
              postgresql_where=text("reversal_of IS NOT NULL"),
              sqlite_where=text("reversal_of IS NOT NULL")),
        Index("uq_payment_receipt_no", "school_id", "receipt_no", unique=True,
              postgresql_where=text("receipt_no IS NOT NULL"),
              sqlite_where=text("receipt_no IS NOT NULL")),
        Index("uq_payment_receipt_code", "receipt_code", unique=True,
              postgresql_where=text("receipt_code IS NOT NULL"),
              sqlite_where=text("receipt_code IS NOT NULL")),
    )

    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    method: Mapped[PaymentMethod] = mapped_column(String(15))
    reference: Mapped[str] = mapped_column(String(80))
    amount: Mapped[float] = mapped_column(Money)
    paid_at: Mapped[date | None] = mapped_column(Date)
    received_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(String(300))

    # the receipt: its number in the school, the code its QR carries, and the
    # bill as it stood then (services/receipts.py). Balancing entries have none.
    receipt_no: Mapped[int | None] = mapped_column(Integer)
    receipt_code: Mapped[str | None] = mapped_column(String(16))
    receipt_snapshot: Mapped[dict | None] = mapped_column(JSON)

    # cancelling: the bursar asks, the admin approves
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_by: Mapped[str | None] = mapped_column(String(36))
    cancel_reason: Mapped[str | None] = mapped_column(String(300))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_by: Mapped[str | None] = mapped_column(String(36))
    # set on the opposite entry: the id of the payment it cancels
    reversal_of: Mapped[str | None] = mapped_column(String(36))
    # set on a refund entry: the id of the online payment it returns
    refund_of: Mapped[str | None] = mapped_column(String(36))


class CashClosing(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """The cash counted at the end of a day. created_by counted it; someone else
    signs. A reopened count stays on record beside the new one."""
    __tablename__ = "cash_closings"
    __table_args__ = (
        Index("uq_cash_closing_day", "school_id", "day", unique=True,
              postgresql_where=text("reopened_at IS NULL"),
              sqlite_where=text("reopened_at IS NULL")),
    )

    day: Mapped[date] = mapped_column(Date)
    expected: Mapped[float] = mapped_column(Money)
    counted: Mapped[float] = mapped_column(Money)
    entries: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(300))
    signed_by: Mapped[str | None] = mapped_column(String(36))
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reopened_by: Mapped[str | None] = mapped_column(String(36))
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reopen_reason: Mapped[str | None] = mapped_column(String(300))
