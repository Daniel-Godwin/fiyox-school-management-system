"""CBT schemas — exam authoring, the student sitting view, and results."""
from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

Term = Literal["first", "second", "third"]
PIN = r"^\d{4,6}$"


# ---------- authoring ----------
class QuestionIn(BaseModel):
    type: str = "single"
    text: str
    options: list[dict] = Field(default_factory=list)  # [{"id","text"}]
    correct: Any = None          # shape depends on type (see model docstring)
    marks: float = 1.0
    sequence: int = 0
    image_id: str | None = None
    topic: str = Field("", max_length=120)


class QuestionOut(BaseModel):
    """Author view — includes the answer key."""
    model_config = ConfigDict(from_attributes=True)
    id: str
    type: str
    text: str
    options: list[dict]
    correct: Any
    marks: float
    sequence: int
    image_id: str | None = None
    topic: str = ""


class ExamIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    subject_id: str
    arm_id: str
    term_id: str
    instructions: str = ""
    duration_minutes: int = Field(30, ge=1, le=300)
    opens_at: datetime | None = None
    closes_at: datetime | None = None
    shuffle_questions: bool = True
    shuffle_options: bool = True
    show_results_immediately: bool = True
    max_attempts: int = Field(1, ge=1, le=10)
    # result-sheet column this test counts towards; None = practice only
    component_id: str | None = None
    # question sourcing: "manual" or "pool" (draw a balanced set from the bank)
    source: str = "manual"
    pool_size: int = Field(0, ge=0, le=200)
    difficulty_ratio: dict = Field(default_factory=dict)
    pool_topics: list[str] | None = Field(None, max_length=50)
    pool_term: Term | None = None
    theory_choose: int = Field(0, ge=0, le=50)      # 0: answer all of them
    # anti-cheat: on for a test that counts, unless the teacher turns it off
    proctored: bool | None = None
    max_violations: int = Field(3, ge=1, le=20)
    pin: str | None = Field(None, pattern=PIN)


class ExamPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    instructions: str | None = None
    duration_minutes: int | None = Field(None, ge=1, le=300)
    opens_at: datetime | None = None
    closes_at: datetime | None = None
    shuffle_questions: bool | None = None
    shuffle_options: bool | None = None
    show_results_immediately: bool | None = None
    max_attempts: int | None = Field(None, ge=1, le=10)
    component_id: str | None = None
    source: str | None = None
    pool_size: int | None = Field(None, ge=0, le=200)
    difficulty_ratio: dict | None = None
    pool_topics: list[str] | None = Field(None, max_length=50)
    pool_term: Term | None = None
    theory_choose: int | None = Field(None, ge=0, le=50)
    proctored: bool | None = None
    max_violations: int | None = Field(None, ge=1, le=20)
    pin: str | None = Field(None, pattern=PIN)


class ExamOut(BaseModel):
    """Summary row used in staff + student lists."""
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    subject_id: str
    arm_id: str
    term_id: str
    duration_minutes: int
    opens_at: datetime | None
    closes_at: datetime | None
    shuffle_questions: bool
    show_results_immediately: bool
    max_attempts: int
    total_marks: float
    question_count: int
    status: str
    scores_status: str = "open"
    to_mark: int = 0                    # written answers waiting for the teacher
    component_id: str | None = None
    shuffle_options: bool = True
    source: str = "manual"
    pool_size: int = 0
    difficulty_ratio: dict = Field(default_factory=dict)
    pool_topics: list[str] | None = None
    pool_term: str | None = None
    theory_choose: int = 0
    proctored: bool = False
    max_violations: int = 3
    # resolved labels for display (filled by the route, not the ORM)
    subject_name: str | None = None
    class_label: str | None = None
    component_name: str | None = None


class ExamDetailOut(ExamOut):
    instructions: str = ""
    pin: str | None = None
    has_sittings: bool = False          # the paper and its rules are fixed
    questions: list[QuestionOut] = Field(default_factory=list)


class AllowanceIn(BaseModel):
    """More time, a later start or another attempt, for these students only."""
    student_ids: list[str] = Field(min_length=1, max_length=200)
    extra_minutes: int = Field(0, ge=0, le=180)
    extra_attempts: int = Field(0, ge=0, le=3)
    start_until: datetime | None = None
    reason: str = Field("", max_length=200)


# ---------- sitting (student) ----------
class StartIn(BaseModel):
    pin: str | None = Field(None, max_length=20)


class SubmitIn(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)  # question_id -> answer
    auto: bool = False  # set by the client when the timer ran out

    @field_validator("answers")
    @classmethod
    def _a_paper_not_a_flood(cls, v: dict) -> dict:
        if len(v) > 500:
            raise ValueError("Too many answers")
        return v


# ---------- question bank ----------
class BankQuestionIn(BaseModel):
    subject_id: str
    class_id: str | None = None      # empty: for every class
    term_name: Term | None = None    # empty: any term
    topic: str = Field("", max_length=120)
    difficulty: str = "medium"       # easy | medium | hard
    type: str = "single"
    text: str
    options: list[dict] = Field(default_factory=list)
    correct: Any = None
    marks: float = 1.0
    active: bool = True
    image_id: str | None = None


class BankQuestionPatch(BaseModel):
    class_id: str | None = None
    term_name: Term | None = None
    topic: str | None = Field(None, max_length=120)
    difficulty: str | None = None
    type: str | None = None
    text: str | None = None
    options: list[dict] | None = None
    correct: Any = None
    marks: float | None = None
    active: bool | None = None
    image_id: str | None = None


class BankBulkIn(BaseModel):
    """Sort several questions at once: only the fields that are sent change."""
    ids: list[str] = Field(min_length=1, max_length=500)
    class_id: str | None = None
    term_name: Term | None = None
    topic: str | None = Field(None, max_length=120)
    difficulty: Literal["easy", "medium", "hard"] | None = None
    delete: bool = False


class BankQuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    subject_id: str
    class_id: str | None = None
    term_name: str | None = None
    topic: str
    difficulty: str
    type: str
    text: str
    options: list[dict]
    correct: Any
    marks: float
    active: bool
    image_id: str | None = None
    subject_name: str | None = None


class BankSummary(BaseModel):
    """What the chosen part of the bank holds."""
    subject_id: str
    easy: int = 0
    medium: int = 0
    hard: int = 0
    total: int = 0
    topics: list[dict] = Field(default_factory=list)     # [{"topic", "count"}]
    all_classes: int = 0                                 # kept for no class in particular


class WatchEvent(BaseModel):
    id: str = Field(min_length=8, max_length=36)       # made on the device
    kind: str = Field(max_length=24)
    detail: str = Field("", max_length=120)
    ago: float = Field(0, ge=0, le=86400, allow_inf_nan=False)   # seconds since it happened


class EventsIn(BaseModel):
    events: list[WatchEvent] = Field(min_length=1, max_length=100)


class ExtendIn(BaseModel):
    minutes: int = Field(5, ge=1, le=180)


class ImportItem(BaseModel):
    text: str = ""
    type: str = "single"
    options: list[dict] = Field(default_factory=list)
    correct: Any = None
    difficulty: str = "medium"
    topic: str = Field("", max_length=120)
    marks: float = 1.0
    image_id: str | None = None


class PasteIn(BaseModel):
    text: str = Field(max_length=300_000)
    subject_id: str | None = None


class BankImportIn(BaseModel):
    class_id: str | None = None
    term_name: Term | None = None
    topic: str = Field("", max_length=120)      # for the questions that name none
    subject_id: str
    questions: list[ImportItem] = Field(default_factory=list, max_length=300)


class FromBankIn(BaseModel):
    """Pull a balanced set of bank questions into a draft exam as real,
    attached questions."""
    count: int = 20
    difficulty_ratio: dict = Field(default_factory=dict)
    ids: list[str] = Field(default_factory=list, max_length=200)     # chosen by hand
    topics: list[str] | None = Field(None, max_length=50)
    term: Term | None = None


# ---------- inspecting, approving and releasing scores ----------
class MarkIn(BaseModel):
    """The teacher's own mark for one student's answer."""
    question_id: str
    marks: float = Field(ge=0, le=100, allow_inf_nan=False)
    reason: str = Field(min_length=3, max_length=200)


class TheoryMarkIn(BaseModel):
    """The mark for one written answer, with a word to the student if wanted."""
    question_id: str
    marks: float = Field(ge=0, le=100, allow_inf_nan=False)
    comment: str = Field("", max_length=1000)


class KeyIn(BaseModel):
    """Put a wrong answer key right for everyone, or give everyone the mark."""
    question_id: str
    correct: Any = None
    everyone: bool = False
    reason: str = Field(min_length=3, max_length=200)


class LateIn(BaseModel):
    accept: bool


class SendScoresIn(BaseModel):
    extra_marks: float = Field(0, ge=0, le=1000, allow_inf_nan=False)
    extra_reason: str = Field("", max_length=300)
    replace_typed: bool = False


class ApproveScoresIn(BaseModel):
    """`extra_marks` empty keeps what the teacher asked for. `seen_sent_at` is the
    request the approver was looking at, so a newer one is never approved unread."""
    extra_marks: float | None = Field(None, ge=0, le=1000, allow_inf_nan=False)
    note: str = Field("", max_length=300)
    seen_sent_at: datetime | None = None


class ReturnScoresIn(BaseModel):
    note: str = Field(min_length=3, max_length=300)
