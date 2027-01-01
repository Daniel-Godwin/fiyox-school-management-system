"""Computer-Based Testing (CBT) tables.

A teacher (or admin) authors a CBTExam for one subject + arm + term, adds
CBTQuestions, then publishes it. Students in that arm sit the exam within its
open window; each sitting is a CBTAttempt whose objective answers are graded
automatically the moment it is submitted.

Statuses are plain strings (not DB enums), matching the result-approval design:
new states never need a migration, only app-level validation.

Question types. All but theory are marked the moment a sitting ends:
    single    - one correct option  (radio)
    multiple  - several correct options, all-or-nothing (checkboxes)
    boolean   - True / False
    short      - short typed answer, matched case/space-insensitively against
                a list of accepted answers
    theory     - a written answer, marked by the teacher; its key is the marking guide
"""
from datetime import datetime

from sqlalchemy import (
    LargeBinary,
    Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text,
    UniqueConstraint, false, text,
)
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, UUIDMixin, TimestampMixin, TenantMixin

# exam lifecycle
EXAM_DRAFT = "draft"
EXAM_PUBLISHED = "published"
EXAM_CLOSED = "closed"
EXAM_STATUSES = (EXAM_DRAFT, EXAM_PUBLISHED, EXAM_CLOSED)

# question types
Q_SINGLE = "single"
Q_MULTIPLE = "multiple"
Q_BOOLEAN = "boolean"
Q_SHORT = "short"
Q_THEORY = "theory"
QUESTION_TYPES = (Q_SINGLE, Q_MULTIPLE, Q_BOOLEAN, Q_SHORT, Q_THEORY)

# attempt lifecycle
ATTEMPT_IN_PROGRESS = "in_progress"
ATTEMPT_SUBMITTED = "submitted"

# how a sitting ended
BY_STUDENT = "student"
BY_TIME = "time"        # the clock ran out; what was saved was marked
BY_TEACHER = "teacher"
BY_RULES = "rules"      # too many warnings

# the road from a marked test to the student and the score sheet:
#   open --teacher sends--> sent --second person--> approved
#                            \--> returned --teacher sends--> sent
SCORES_OPEN = "open"
SCORES_SENT = "sent"
SCORES_RETURNED = "returned"
SCORES_APPROVED = "approved"

# difficulty tags for the question bank
DIFF_EASY = "easy"
DIFF_MEDIUM = "medium"
DIFF_HARD = "hard"
DIFFICULTIES = (DIFF_EASY, DIFF_MEDIUM, DIFF_HARD)

# how an exam sources its questions
SOURCE_MANUAL = "manual"   # author writes questions directly on the exam
SOURCE_POOL = "pool"       # each sitting draws a balanced set from the bank
EXAM_SOURCES = (SOURCE_MANUAL, SOURCE_POOL)
DEFAULT_DIFFICULTY_RATIO = {"easy": 40, "medium": 40, "hard": 20}


class CBTExam(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """One computer-based test for a subject + arm + term."""
    __tablename__ = "cbt_exams"

    title: Mapped[str] = mapped_column(String(160))
    instructions: Mapped[str] = mapped_column(Text, default="")
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.id"))
    arm_id: Mapped[str] = mapped_column(ForeignKey("class_arms.id"))
    term_id: Mapped[str] = mapped_column(ForeignKey("terms.id"))
    # optional link to a result-sheet column (Test 1, Exam, ...). When set, each
    # sitting's score is scaled to that component's max and written into the
    # student's ScoreEntry on submit, so CBT results flow into the report card.
    # Null means "practice only — does not count towards results".
    component_id: Mapped[str | None] = mapped_column(
        ForeignKey("assessment_components.id"))

    duration_minutes: Mapped[int] = mapped_column(Integer, default=30)
    # scheduling window — null means "available as soon as published"
    opens_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closes_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    shuffle_questions: Mapped[bool] = mapped_column(Boolean, default=True)
    # randomise the display order of a question's options per sitting
    shuffle_options: Mapped[bool] = mapped_column(Boolean, default=True)
    # does the student see their score the moment they submit?
    show_results_immediately: Mapped[bool] = mapped_column(Boolean, default=True)
    max_attempts: Mapped[int] = mapped_column(Integer, default=1)

    # anti-cheat: force full-screen + lock copy/paste/right-click, and auto-submit
    # once a sitting accrues this many tab-switch / visibility violations
    proctored: Mapped[bool] = mapped_column(Boolean, default=False)
    max_violations: Mapped[int] = mapped_column(Integer, default=3)

    # question sourcing: "manual" (author's own questions) or "pool" (each
    # sitting draws a balanced subset from the tenant's question bank)
    source: Mapped[str] = mapped_column(String(10), default=SOURCE_MANUAL,
                                        server_default=SOURCE_MANUAL)
    # pool exams: how many questions to draw, and the difficulty mix (percentages)
    pool_size: Mapped[int] = mapped_column(Integer, default=0)
    difficulty_ratio: Mapped[dict] = mapped_column(JSON, default=dict)
    # which of the bank's questions a pool draws from; empty means all of them
    pool_topics: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    pool_term: Mapped[str | None] = mapped_column(String(10))

    # students answer any this many of the theory questions; 0 means all
    theory_choose: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    # cached on publish so lists/results need not re-sum the questions
    total_marks: Mapped[float] = mapped_column(Float, default=0.0)
    question_count: Mapped[int] = mapped_column(Integer, default=0)

    status: Mapped[str] = mapped_column(String(12), default=EXAM_DRAFT)
    # said aloud in the room, so nobody starts from outside it. Staff only.
    pin: Mapped[str | None] = mapped_column(String(6))

    # nobody outside the staff sees a score, and nothing reaches the score
    # sheet, until a second person approves it
    scores_status: Mapped[str] = mapped_column(
        String(10), default=SCORES_OPEN, server_default=SCORES_OPEN)
    # marks added to every student's score, never above full marks. The score
    # each student earned is kept on the attempt.
    extra_marks: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    extra_reason: Mapped[str | None] = mapped_column(String(300))
    # put the test's score over one a teacher typed? No, unless they say so
    replace_typed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false())
    scores_sent_by: Mapped[str | None] = mapped_column(String(36))
    scores_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scores_decided_by: Mapped[str | None] = mapped_column(String(36))
    scores_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scores_note: Mapped[str | None] = mapped_column(String(300))

    __table_args__ = (
        # one live test per score column, for each class
        Index("uq_cbt_exam_column", "school_id", "subject_id", "arm_id", "term_id",
              "component_id", unique=True,
              postgresql_where=text("deleted_at IS NULL AND component_id IS NOT NULL"),
              sqlite_where=text("deleted_at IS NULL AND component_id IS NOT NULL")),
    )


class CBTQuestion(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """A single question on an exam.

    `options` holds [{"id": "a", "text": "..."}, ...] for single/multiple;
    boolean and short store no options.
    `correct` holds the answer key, shape depending on type:
        single   -> option id            e.g. "b"
        multiple -> list of option ids    e.g. ["a", "c"]
        boolean  -> bool                  e.g. true
        short    -> list of accepted str  e.g. ["8", "eight"]
        theory   -> the marking guide     e.g. "2 marks for each point" (staff only)
    The answer key is NEVER sent to a student while they sit the exam.
    """
    __tablename__ = "cbt_questions"

    exam_id: Mapped[str] = mapped_column(
        ForeignKey("cbt_exams.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(12), default=Q_SINGLE)
    text: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[list] = mapped_column(JSON, default=list)
    correct: Mapped[dict | list | str | bool] = mapped_column(JSON, default=dict)
    marks: Mapped[float] = mapped_column(Float, default=1.0)
    topic: Mapped[str] = mapped_column(String(120), default="", server_default="")
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    image_id: Mapped[str | None] = mapped_column(
        ForeignKey("cbt_images.id", ondelete="SET NULL"))


class CBTImage(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """A picture or diagram for a question: small, made by services/cbt_bank, and
    never changed, so a paper keeps the picture it was written with."""
    __tablename__ = "cbt_images"

    image: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    mime: Mapped[str] = mapped_column(String(20), default="image/webp", nullable=False)


class CBTBankQuestion(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """A reusable question in the tenant's bank, tagged by topic and difficulty.

    Same answer-key shape as CBTQuestion. A pool exam draws a balanced subset of
    these per sitting; the drawn questions are snapshotted onto the attempt, so
    editing the bank later never changes a sitting already in progress.
    """
    __tablename__ = "cbt_bank_questions"

    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.id"), index=True)
    # the class level (JSS1, SS3) and the term of the year it is taught in; empty
    # means it is for every class, or any term
    class_id: Mapped[str | None] = mapped_column(
        ForeignKey("school_classes.id", ondelete="SET NULL"))
    term_name: Mapped[str | None] = mapped_column(String(10))
    image_id: Mapped[str | None] = mapped_column(
        ForeignKey("cbt_images.id", ondelete="SET NULL"))
    term_id: Mapped[str | None] = mapped_column(ForeignKey("terms.id"))
    topic: Mapped[str] = mapped_column(String(120), default="")
    difficulty: Mapped[str] = mapped_column(String(8), default=DIFF_MEDIUM, index=True)

    type: Mapped[str] = mapped_column(String(12), default=Q_SINGLE)
    text: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[list] = mapped_column(JSON, default=list)
    correct: Mapped[dict | list | str | bool] = mapped_column(JSON, default=dict)
    marks: Mapped[float] = mapped_column(Float, default=1.0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (
        # the hot path: count/draw by subject + difficulty within one school
        Index("ix_cbt_bank_school_subject_diff",
              "school_id", "subject_id", "difficulty"),
    )


class CBTAttempt(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """One student's sitting of one exam. Auto-graded on submit."""
    __tablename__ = "cbt_attempts"
    __table_args__ = (
        UniqueConstraint("exam_id", "student_id", "attempt_no",
                         name="uq_cbt_attempt"),
    )

    exam_id: Mapped[str] = mapped_column(
        ForeignKey("cbt_exams.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # the moment this sitting must end by (started_at + duration, capped at
    # closes_at). Stored so a resumed sitting keeps its original deadline.
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    status: Mapped[str] = mapped_column(String(12), default=ATTEMPT_IN_PROGRESS)
    # this sitting's unique, frozen question set + display order: a list of
    # question ids (into cbt_questions for manual exams, cbt_bank_questions for
    # pool exams). Snapshotted at start so a refresh or device switch is stable.
    question_order: Mapped[list] = mapped_column(JSON, default=list)
    # the questions themselves, with their answers, as they were at the start:
    # editing or deleting one later changes no sitting. Empty on sittings from
    # before this was kept, which read the live questions.
    paper: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    # per-question option display order: {question_id: [option_id, ...]}
    option_orders: Mapped[dict] = mapped_column(JSON, default=dict)
    # {question_id: answer} — answer shape mirrors a question's `correct`
    answers: Mapped[dict] = mapped_column(JSON, default=dict)
    # per-question outcome snapshot at grading: {question_id: {"correct":bool,"marks":n}}
    breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    max_score: Mapped[float] = mapped_column(Float, default=0.0)
    # the test's rule at the start: any this many theory answers count, the best ones
    theory_choose: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # written answers no teacher has marked yet; the score is not final until 0
    to_mark: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # true when submitted because the timer ran out rather than by the student
    auto_submitted: Mapped[bool] = mapped_column(Boolean, default=False)
    ended_by: Mapped[str | None] = mapped_column(String(10))
    # answers that arrived after time was up, for the teacher to accept or refuse
    late_answers: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    late_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    late_accepted: Mapped[bool | None] = mapped_column(Boolean)
    # what the warnings are counted from; see services/cbt_watch
    copy_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    leave_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    device_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    device_id: Mapped[str | None] = mapped_column(String(64))   # the one device allowed
    last_ip: Mapped[str | None] = mapped_column(String(64))
    # every warning of this sitting, also after the teacher has unlocked it
    violation_count: Mapped[int] = mapped_column(Integer, default=0)


class CBTViolation(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """An anti-cheat event captured during a sitting, for the proctor log."""
    __tablename__ = "cbt_violations"
    __table_args__ = (
        # an event the device sends twice is kept once
        Index("uq_cbt_violation_client", "attempt_id", "client_id", unique=True,
              postgresql_where=text("client_id IS NOT NULL"),
              sqlite_where=text("client_id IS NOT NULL")),
    )

    attempt_id: Mapped[str] = mapped_column(
        ForeignKey("cbt_attempts.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24), default="tab_switch")
    detail: Mapped[str] = mapped_column(String(255), default="")
    client_id: Mapped[str | None] = mapped_column(String(36))
    happened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CBTAllowance(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """What one student may do in one test that the class may not: more minutes,
    a later start, another attempt. Also counts wrong PINs, so none is guessed."""
    __tablename__ = "cbt_allowances"
    __table_args__ = (UniqueConstraint("exam_id", "student_id", name="uq_cbt_allowance"),)

    exam_id: Mapped[str] = mapped_column(ForeignKey("cbt_exams.id", ondelete="CASCADE"))
    student_id: Mapped[str] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), index=True)
    extra_minutes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    extra_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    start_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(String(200), default="", server_default="")
    pin_tries: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pin_wait_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def gives(self) -> bool:
        return bool(self.extra_minutes or self.extra_attempts or self.start_until)
