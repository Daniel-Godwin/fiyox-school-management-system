"""Schema package — re-exports every domain schema so callers can do
`from app.schemas import X` regardless of which module it lives in.

Each domain owns its own file (auth, school, student, results). New modules
(fees, attendance, ...) add their own file here and extend this re-export.
"""
from app.schemas.auth import Token, LoginIn, UserOut
from app.schemas.school import SchoolCreate, SchoolOut
from app.schemas.student import StudentCreate, StudentOut, RenumberIn, LeaveIn, ReturnIn
from app.schemas.results import (
    ComponentIn, ComponentOut, ScoreRow, BulkScoresIn, ComputeIn, TermResultUpdate,
)
from app.schemas.fees import (
    CategoryIn, CategoryOut, StructureIn, StructureOut,
    GenerateInvoicesIn, InvoiceOut, PaymentIn, PaymentOut,
)
from app.schemas.attendance import (
    MarkRecord, MarkAttendanceIn, AttendanceRow, AttendanceSummary,
)
from app.schemas.communication import AnnouncementIn, AnnouncementOut
from app.schemas.notifications import FeeReminderIn, MessageLogOut
from app.schemas.setup import (
    SessionIn, TermIn, ClassIn, ArmIn, SubjectIn, QuickSetupIn,
)
from app.schemas.users import (
    UserCreate, UserAdminOut, UserCreatedOut, UserStatusIn, WardLinkIn,
    ChangePasswordIn,
)
from app.schemas.cbt import (
    QuestionIn, QuestionOut, ExamIn, ExamPatch, ExamOut, ExamDetailOut, SubmitIn,
    BankQuestionIn, BankQuestionPatch, BankQuestionOut, BankSummary, EventsIn,
    BankBulkIn, PasteIn, AllowanceIn, StartIn, ExtendIn, ImportItem, BankImportIn, FromBankIn, MarkIn, TheoryMarkIn, KeyIn, LateIn,
    SendScoresIn, ApproveScoresIn, ReturnScoresIn,
)
from app.schemas.admissions import (
    ApplicationIn, ApplicantCredentials, EntranceSubmitIn,
    AdmTestIn, AdmTestPatch, AdmQuestionIn, ApplicantStatusIn, AdmitIn,
    AutoReconcileIn, ManualProposeIn, ApplicantIdsIn,
)
from app.schemas.finance import (
    CategoryIn as ExpenseCategoryIn, ExpenseIn, IncomeIn, SalaryIn,
    PayrollRunIn, PayslipAdjustIn,
)

__all__ = [
    "Token", "LoginIn", "UserOut",
    "SchoolCreate", "SchoolOut",
    "StudentCreate", "StudentOut", "RenumberIn", "LeaveIn", "ReturnIn",
    "ComponentIn", "ComponentOut", "ScoreRow", "BulkScoresIn",
    "ComputeIn", "TermResultUpdate",
    "CategoryIn", "CategoryOut", "StructureIn", "StructureOut",
    "GenerateInvoicesIn", "InvoiceOut", "PaymentIn", "PaymentOut",
    "MarkRecord", "MarkAttendanceIn", "AttendanceRow", "AttendanceSummary",
    "AnnouncementIn", "AnnouncementOut",
    "FeeReminderIn", "MessageLogOut",
    "UserCreate", "UserAdminOut", "UserCreatedOut", "UserStatusIn",
    "WardLinkIn", "ChangePasswordIn",
    "SessionIn", "TermIn", "ClassIn", "ArmIn", "SubjectIn", "QuickSetupIn",
    "QuestionIn", "QuestionOut", "ExamIn", "ExamPatch", "ExamOut",
    "ExamDetailOut", "SubmitIn",
    "BankQuestionIn", "BankQuestionPatch", "BankQuestionOut", "BankSummary",
    "EventsIn", "ExtendIn", "ImportItem", "BankImportIn", "FromBankIn",
    "ApplicationIn", "ApplicantCredentials", "EntranceSubmitIn",
    "AdmTestIn", "AdmTestPatch", "AdmQuestionIn", "ApplicantStatusIn", "AdmitIn",
    "AutoReconcileIn", "ManualProposeIn", "ApplicantIdsIn",
    "ExpenseCategoryIn", "ExpenseIn", "IncomeIn", "SalaryIn",
    "PayrollRunIn", "PayslipAdjustIn",
]
