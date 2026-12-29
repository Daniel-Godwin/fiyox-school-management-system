"""The tenant (School) and platform/tenant Users with RBAC roles."""
import enum
from datetime import date, datetime
from sqlalchemy import (
    Boolean, Date, DateTime, Integer, JSON, String, UniqueConstraint, Text, false, true,
)
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, UUIDMixin, TimestampMixin


class Role(str, enum.Enum):
    SUPER_ADMIN = "super_admin"      # you: the platform owner, no school
    SCHOOL_ADMIN = "school_admin"    # operations: setup, students, staff, data entry
    PROPRIETOR = "proprietor"        # owns the school: sees all of it, final word on money
    PRINCIPAL = "principal"          # oversight: approves results, final word on money
    BURSAR = "bursar"                # fees & payments
    TEACHER = "teacher"              # subject and/or form teacher
    STUDENT = "student"
    PARENT = "parent"                # guardian, read-only on their ward(s)


# Sensible Nigerian default grading: CA 40 + Exam 60, WAEC-style bands.
DEFAULT_GRADING = {
    "ca_weight": 40,
    "exam_weight": 60,
    "bands": [
        {"min": 75, "grade": "A1", "remark": "Excellent"},
        {"min": 70, "grade": "B2", "remark": "Very Good"},
        {"min": 65, "grade": "B3", "remark": "Good"},
        {"min": 60, "grade": "C4", "remark": "Credit"},
        {"min": 55, "grade": "C5", "remark": "Credit"},
        {"min": 50, "grade": "C6", "remark": "Credit"},
        {"min": 45, "grade": "D7", "remark": "Pass"},
        {"min": 40, "grade": "E8", "remark": "Pass"},
        {"min": 0, "grade": "F9", "remark": "Fail"},
    ],
}

# Primary & nursery pupils are graded on a simpler descriptive scale rather than
# the WAEC A1-F9 codes. A primary/nursery class uses these unless the school has
# set its own `primary_bands`; secondary classes always use `bands` above.
PRIMARY_GRADING_BANDS = [
    {"min": 80, "grade": "A", "remark": "Excellent"},
    {"min": 70, "grade": "B", "remark": "Very Good"},
    {"min": 60, "grade": "C", "remark": "Good"},
    {"min": 50, "grade": "D", "remark": "Fair"},
    {"min": 40, "grade": "E", "remark": "Pass"},
    {"min": 0, "grade": "F", "remark": "Needs Improvement"},
]


def bands_for_category(grading_config: dict | None, category) -> list[dict]:
    """The grade bands that apply to a class of this category.

    Nursery/primary classes use the school's `primary_bands` if set, else the
    sensible primary default; every other class uses the main `bands` (WAEC by
    default). `category` may be a ClassCategory or its string value.
    """
    cfg = grading_config or {}
    cat = str(getattr(category, "value", category) or "").lower()
    if cat in ("nursery", "primary"):
        return cfg.get("primary_bands") or PRIMARY_GRADING_BANDS
    return cfg.get("bands") or DEFAULT_GRADING["bands"]


class School(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "schools"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # login subdomain / code, e.g. "gss-ikeja" -> gss-ikeja.fiyox.ng
    slug: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(String(300))
    state: Mapped[str | None] = mapped_column(String(60))
    # These hold base64 data URIs (tens of thousands of characters), not URLs.
    # Text, not String(n): Postgres enforces varchar limits strictly and would
    # reject an image with StringDataRightTruncation.
    logo_url: Mapped[str | None] = mapped_column(Text)
    # principal's signature and the school stamp, printed on the report card
    signature_url: Mapped[str | None] = mapped_column(Text)
    stamp_url: Mapped[str | None] = mapped_column(Text)
    principal_name: Mapped[str | None] = mapped_column(String(120))
    primary_color: Mapped[str] = mapped_column(String(9), default="#0B1F3A")
    # admission numbers are generated per school as <prefix>/<2-digit year>/<serial>.
    # prefix null falls back to the school name's initials; pad is the serial width
    # (3 -> 001, 4 -> 0001).
    admission_prefix: Mapped[str | None] = mapped_column(String(12))
    admission_pad: Mapped[int] = mapped_column(Integer, default=3)
    # per-school configurable grading & policies
    grading_config: Mapped[dict] = mapped_column(JSON, default=DEFAULT_GRADING)
    withhold_results_on_debt: Mapped[bool] = mapped_column(Boolean, default=False)
    # when off (the default), a school admin computes and publishes results in
    # one step, as before. When on, results must pass the approval gate
    # (submit -> approve) before they can be published. Off by default so a
    # school mid-term sees no change until it opts in.
    result_approval_required: Mapped[bool] = mapped_column(Boolean, default=False)
    # behaviour traits the form teacher rates 1-5 on the report card; each
    # school sets its own list. Empty means the school hasn't configured any.
    affective_traits: Mapped[list] = mapped_column(JSON, default=list)
    # psychomotor skills the school rates 1-5 on the report card (Handwriting,
    # Sports, Drawing...). A separate list from the affective/character traits.
    psychomotor_traits: Mapped[list] = mapped_column(JSON, default=list)
    # parents only see "Pay online" when the school has switched it on; pilots
    # start with it off until the school is ready for live payments
    online_payments_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # automatic SMS/email to a student's parent when a term result is published
    # or a fee payment is recorded. On by default; a school can switch it off
    # (e.g. to control SMS cost) from settings.
    parent_notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # the proprietor's morning email, and the last day it covered (services/daily.py)
    daily_summary_enabled: Mapped[bool] = mapped_column(Boolean, default=True,
                                                        server_default=true())
    daily_summary_day: Mapped[date | None] = mapped_column(Date)
    # the last receipt number issued (see services/receipts.py)
    receipt_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    # where this school's online money settles (services/online.py). Set by the
    # platform owner from Paystack's own answer; the account number is not kept.
    paystack_subaccount: Mapped[str | None] = mapped_column(String(60))
    paystack_mode: Mapped[str | None] = mapped_column(String(8))
    paystack_name: Mapped[str | None] = mapped_column(String(200))
    paystack_bank: Mapped[str | None] = mapped_column(String(120))
    paystack_last4: Mapped[str | None] = mapped_column(String(4))
    paystack_bearer: Mapped[str] = mapped_column(String(12), default="subaccount",
                                                 server_default="subaccount")
    # whether nursery & primary report cards show competitive class positions.
    # On by default (unchanged behaviour); a school can switch it off so young
    # pupils' report cards carry grades and remarks without ranking.
    rank_nursery_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    # AI-drafted report card comments send a pupil's first name and results to an
    # outside company. On by default; only the platform owner can switch it off
    # or on again (never the school's own settings endpoint).
    ai_comments_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False)
    # default roll-call mode for the attendance register: "full_day" (one call
    # sets both AM+PM sessions) or "split" (separate morning/afternoon calls).
    attendance_mode: Mapped[str] = mapped_column(
        String(10), default="full_day", server_default="full_day")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class User(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "users"
    # email is unique *within* a school; super_admin has school_id = None
    __table_args__ = (UniqueConstraint("school_id", "email", name="uq_user_school_email"),)

    # nullable because the platform super_admin belongs to no school
    school_id: Mapped[str | None] = mapped_column(String(36), index=True)
    email: Mapped[str] = mapped_column(String(200), index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(String(20), default=Role.STUDENT)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(40))
    # set only by the verification flow — never directly by an admin — so a
    # tick genuinely means "a code sent to this contact came back correct"
    phone_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # True while the account is still on an admin-issued temporary password; the
    # dashboard nudges the user to set their own, and change-password clears it
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False)
    # updated on each successful login, surfaced on the Account page
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None, nullable=True)
    # opt-in two-factor: when on, login emails a one-time code as a second step
    two_factor_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False)
