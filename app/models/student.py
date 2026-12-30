"""Students, per-session enrollment (promotion history), guardians, teaching load."""
import enum
from sqlalchemy import Boolean, Date, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, UUIDMixin, TimestampMixin, TenantMixin


class Gender(str, enum.Enum):
    MALE = "male"
    FEMALE = "female"


class Student(Base, UUIDMixin, TimestampMixin, TenantMixin):
    __tablename__ = "students"

    admission_number: Mapped[str] = mapped_column(String(40), index=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    other_names: Mapped[str | None] = mapped_column(String(100))
    gender: Mapped[Gender] = mapped_column(String(10))
    date_of_birth: Mapped["Date | None"] = mapped_column(Date)
    date_admitted: Mapped["Date | None"] = mapped_column(Date)
    # current placement (denormalised for fast lookups; history lives in Enrollment)
    current_arm_id: Mapped[str | None] = mapped_column(ForeignKey("class_arms.id"), index=True)
    # optional login account for the student
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    # false once they leave: off every class list and new bill, while their
    # results, bills and debts stay
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    left_on: Mapped["Date | None"] = mapped_column(Date)
    left_reason: Mapped[str | None] = mapped_column(String(200))


class Enrollment(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """Which arm a student sat in for a given session — the promotion trail."""
    __tablename__ = "enrollments"

    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    session_id: Mapped[str] = mapped_column(ForeignKey("academic_sessions.id"))
    arm_id: Mapped[str] = mapped_column(ForeignKey("class_arms.id"))


class Guardian(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """Links a parent User to a student (a parent can have several wards)."""
    __tablename__ = "guardians"

    parent_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    relationship: Mapped[str | None] = mapped_column(String(40))  # Father, Mother...


class AssignmentKind(str, enum.Enum):
    """What an assignment grants.

    SUBJECT_TEACHER — teaches one subject in one arm (the historical row shape;
    ``subject_id`` is set). FORM_MASTER — pastoral charge of a whole arm
    (``subject_id`` is NULL); grants class-level access (attendance, roster,
    consolidated results) without any subject-score write for subjects the
    teacher doesn't separately teach.
    """
    SUBJECT_TEACHER = "subject_teacher"
    FORM_MASTER = "form_master"


class TeachingAssignment(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """A teacher's charge over a class: a subject in an arm, or form-mastery of
    an arm. Drives result-entry, attendance and question-bank access.

    Scoped to an academic session (``session_id``): only assignments for the
    school's *current* session (or legacy rows with no session) grant access,
    so last year's teachers don't retain this year's classes. Optional
    ``starts_on``/``ends_on`` bound an assignment to a date window (e.g. a
    teacher covering a term); NULL means open-ended.
    """
    __tablename__ = "teaching_assignments"

    teacher_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    # NULL for form-master rows; set for subject-teacher rows.
    subject_id: Mapped[str | None] = mapped_column(ForeignKey("subjects.id"), nullable=True)
    arm_id: Mapped[str] = mapped_column(ForeignKey("class_arms.id"))
    kind: Mapped[str] = mapped_column(
        String(20), default=AssignmentKind.SUBJECT_TEACHER.value,
        server_default=AssignmentKind.SUBJECT_TEACHER.value, nullable=False)
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("academic_sessions.id"), nullable=True)
    starts_on: Mapped["Date | None"] = mapped_column(Date, nullable=True)
    ends_on: Mapped["Date | None"] = mapped_column(Date, nullable=True)
