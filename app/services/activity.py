"""The audit log, in words a proprietor can read.

audit_logs holds table names, ids and old/new values. This turns a page of them
into who did what, to whom, and what changed.
"""
import re
from datetime import datetime, timezone

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academics import ClassArm, SchoolClass, Subject
from app.models.audit import AuditLog
from app.models.cbt import CBTAttempt, CBTExam
from app.models.fees import CashClosing, FeeCategory, FeeStructure, Invoice, Payment
from app.models.finance import (
    Expense, ExpenseCategory, IncomeEntry, PayrollRun, Payslip, SalaryStructure,
)
from app.models.results import ScoreEntry, TermResult
from app.models.school import Role, User
from app.models.student import Student

AREAS: dict[str, tuple[str, ...]] = {
    "money": ("payments", "invoices", "invoice_items", "fee_categories",
              "fee_structures", "expenses", "expense_categories", "income_entries",
              "cash_closings", "online_payments", "fee_dates",
              "scholarships"),
    "payroll": ("salary_structures", "payroll_runs", "payslips"),
    "results": ("score_entries", "term_results", "cbt_exams", "cbt_questions",
                "cbt_attempts"),
    "people": ("students", "users", "guardians", "teaching_assignments", "applicants"),
    "school": ("schools", "school", "school_classes", "class_arms", "subjects",
               "terms", "lessons", "announcements", "attendance"),
}
# what each person earns is for the bursar's and admin's eyes, not the principal's
PRIVATE_FROM_PRINCIPAL = AREAS["payroll"]

_THING = {
    "payments": "payment", "invoices": "bill", "invoice_items": "bill breakdown",
    "fee_categories": "fee category", "fee_structures": "class fee",
    "expenses": "expense", "expense_categories": "expense category",
    "income_entries": "other income", "cash_closings": "daily cash count",
    "online_payments": "online payment", "fee_dates": "payment dates for the term",
    "scholarships": "scholarship",
    "salary_structures": "salary", "payroll_runs": "payroll", "payslips": "payslip",
    "score_entries": "score", "term_results": "result", "cbt_exams": "CBT test",
    "cbt_questions": "CBT question", "cbt_attempts": "CBT sitting", "students": "student", "users": "account",
    "guardians": "parent link", "teaching_assignments": "teaching assignment",
    "applicants": "applicant", "schools": "school settings", "school": "school data",
    "school_classes": "class", "class_arms": "class arm", "subjects": "subject",
    "terms": "term", "lessons": "timetable", "announcements": "announcement",
    "attendance": "attendance",
}
_DID = {
    "create": "added", "update": "changed", "delete": "removed", "publish": "published",
    "cancel": "cancelled", "cancel_request": "asked to cancel",
    "cancel_decline": "declined to cancel", "credit": "moved credit to",
    "export": "downloaded", "impersonate": "opened the school as",
    "offboard": "closed", "reopen": "reopened", "pay": "marked as paid",
    "sign": "signed", "discount": "changed the discount on",
    "discount_request": "asked for a discount on",
    "discount_decline": "declined a discount on",
    "time_request": "asked for extra time on", "time_decline": "declined extra time on",
    "extra_time": "changed the payment dates of",
    "send": "sent for approval", "extend": "gave more time on", "end": "ended",
    "stop": "stopped", "leave": "marked as left", "return": "brought back",
    "approve_request": "asked for approval of", "approve": "approved",
    "decline": "declined", "withdraw": "took back a request about", "refund": "refunded", "handle": "dealt with",
    "connect": "changed where online money goes in",
    "disconnect": "stopped online money in",
}
_SPECIAL = {("create", "payments"): "recorded", ("create", "invoices"): "issued",
            ("create", "expenses"): "recorded", ("create", "income_entries"): "recorded",
            ("create", "cash_closings"): "submitted"}
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_MONEY_FIELDS = {"amount", "discount", "gross", "deduction", "net", "total_net", "credit",
                 "expected", "counted", "difference"}
_HIDDEN = {"acted_by_platform_owner", "impersonated_by"}


async def _by_id(db: AsyncSession, model, ids: set[str]) -> dict:
    if not ids:
        return {}
    return {r.id: r for r in (await db.execute(
        select(model).where(model.id.in_(ids)))).scalars().all()}


def _full(p) -> str:
    return f"{p.first_name} {p.last_name}".strip()


async def _subjects(db: AsyncSession, rows: list[AuditLog]) -> dict[tuple[str, str], str]:
    """(table, record id) -> the person or thing the entry is about."""
    want: dict[str, set[str]] = {}
    for r in rows:
        if r.record_id:
            want.setdefault(r.table_name, set()).add(r.record_id)
    get = lambda t: want.get(t, set())  # noqa: E731
    out: dict[tuple[str, str], str] = {}

    pays = await _by_id(db, Payment, get("payments"))
    # a credit entry is logged against the bill it paid
    invoices = await _by_id(db, Invoice, get("invoices") | get("invoice_items")
                            | {p.invoice_id for p in pays.values()}
                            | {i for i in get("payments") if i not in pays})
    scores = await _by_id(db, ScoreEntry, get("score_entries"))
    results = await _by_id(db, TermResult, get("term_results"))
    sittings = await _by_id(db, CBTAttempt, get("cbt_attempts"))
    exams = await _by_id(db, CBTExam, get("cbt_exams")
                         | {a.exam_id for a in sittings.values()})
    students = await _by_id(db, Student, get("students") | get("scholarships")
                            | {i.student_id for i in invoices.values()}
                            | {s.student_id for s in scores.values()}
                            | {t.student_id for t in results.values()}
                            | {a.student_id for a in sittings.values()})
    subjects = await _by_id(db, Subject, get("subjects")
                            | {s.subject_id for s in scores.values()})
    slips = await _by_id(db, Payslip, get("payslips"))
    salaries = await _by_id(db, SalaryStructure, get("salary_structures"))
    users = await _by_id(db, User, get("users")
                         | {s.staff_user_id for s in slips.values()}
                         | {s.staff_user_id for s in salaries.values()})
    fees = await _by_id(db, FeeStructure, get("fee_structures"))
    cats = await _by_id(db, FeeCategory, get("fee_categories")
                        | {f.category_id for f in fees.values()})
    classes = await _by_id(db, SchoolClass, get("school_classes")
                           | {f.class_id for f in fees.values()})

    def student(sid):
        s = students.get(sid)
        return _full(s) if s else ""

    def put(table, rid, text):
        if text:
            out[(table, rid)] = text

    for i, p in pays.items():
        inv = invoices.get(p.invoice_id)
        put("payments", i, student(inv.student_id) if inv else "")
    for i, inv in invoices.items():
        for t in ("payments", "invoices", "invoice_items"):
            put(t, i, f"{student(inv.student_id)} ({inv.invoice_number})")
    for i, s in scores.items():
        subj = subjects.get(s.subject_id)
        put("score_entries", i, student(s.student_id) + (f", {subj.name}" if subj else ""))
    for i, t in results.items():
        put("term_results", i, student(t.student_id))
    for i, x in exams.items():
        put("cbt_exams", i, x.title)
    for i, a in sittings.items():
        put("cbt_attempts", i, f"{student(a.student_id)}, {exams[a.exam_id].title}")
    for i in get("students"):
        put("students", i, student(i))
    for i in get("scholarships"):       # logged against the student
        put("scholarships", i, student(i))
    for i, u in users.items():
        put("users", i, _full(u))
    for table, rows_ in (("payslips", slips), ("salary_structures", salaries)):
        for i, s in rows_.items():
            put(table, i, _full(users[s.staff_user_id]) if s.staff_user_id in users else "")
    for i, f in fees.items():
        put("fee_structures", i, ", ".join(x.name for x in (
            classes.get(f.class_id), cats.get(f.category_id)) if x))
    for table, rows_, attr in (
            ("fee_categories", cats, "name"), ("school_classes", classes, "name"),
            ("subjects", subjects, "name"),
            ("expenses", await _by_id(db, Expense, get("expenses")), "description"),
            ("expense_categories",
             await _by_id(db, ExpenseCategory, get("expense_categories")), "name"),
            ("income_entries", await _by_id(db, IncomeEntry, get("income_entries")), "source"),
            ("payroll_runs", await _by_id(db, PayrollRun, get("payroll_runs")), "label")):
        for i, x in rows_.items():
            put(table, i, getattr(x, attr))
    for i, c in (await _by_id(db, CashClosing, get("cash_closings"))).items():
        put("cash_closings", i, str(c.day))
    return out


def _pairs(changes: dict) -> list[tuple[str, object, object]]:
    """Every change as (field, old, new); some older entries hold a bare value."""
    out = []
    for field, v in (changes or {}).items():
        if field in _HIDDEN:
            continue
        if isinstance(v, dict) and set(v) <= {"old", "new"}:
            out.append((field, v.get("old"), v.get("new")))
        else:
            out.append((field, None, v))
    return out


def _show(field: str, value, names: dict[str, str]) -> str | None:
    if value is None or value == "" or value == "***":
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        if field in _MONEY_FIELDS:
            return f"₦{value:,.2f}".replace("₦-", "-₦")
        return f"{value:g}"
    text = str(value)
    if _UUID.match(text):
        return names.get(text)          # an id nobody can read is left out
    if isinstance(value, (dict, list)):
        return "updated"
    if text.startswith("data:"):
        return "a picture"
    return text.replace("InvoiceStatus.", "").replace("_", " ")[:300]


async def activity(db: AsyncSession, school_id: str, *, viewer: User,
                   area: str | None = None, user_id: str | None = None,
                   start: datetime | None = None, end: datetime | None = None,
                   before: str | None = None, limit: int = 100) -> dict:
    stmt = select(AuditLog).where(AuditLog.school_id == school_id)
    if viewer.role == Role.PRINCIPAL:
        stmt = stmt.where(AuditLog.table_name.not_in(PRIVATE_FROM_PRINCIPAL))
    if area:
        stmt = stmt.where(AuditLog.table_name.in_(AREAS[area]))
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if start:
        stmt = stmt.where(AuditLog.created_at >= start)
    if end:
        stmt = stmt.where(AuditLog.created_at < end)
    if before:
        # carry on after the last entry already shown
        last = await db.get(AuditLog, before)
        if last and last.school_id == school_id:
            stmt = stmt.where(or_(
                AuditLog.created_at < last.created_at,
                and_(AuditLog.created_at == last.created_at, AuditLog.id < last.id)))
    rows = list((await db.execute(stmt.order_by(
        AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1))).scalars().all())
    more, rows = len(rows) > limit, rows[:limit]

    about = await _subjects(db, rows)
    ids = {r.user_id for r in rows if r.user_id}
    for r in rows:
        ids |= {str(x) for _, o, n in _pairs(r.changes) for x in (o, n)
                if isinstance(x, str) and _UUID.match(x)}
    people = await _by_id(db, User, ids)
    names = {i: ("Fiyox support" if u.role == Role.SUPER_ADMIN else _full(u))
             for i, u in people.items()}
    names |= {i: _full(s) for i, s in (await _by_id(db, Student, ids - set(names))).items()}
    names |= {i: a.name for i, a in (await _by_id(db, ClassArm, ids - set(names))).items()}

    entries = []
    for r in rows:
        acted = (r.changes or {}).get("acted_by_platform_owner")
        who = "Fiyox support" if acted else names.get(r.user_id or "", "Fiyox (automatic)")
        did = _SPECIAL.get((r.action, r.table_name)) or _DID.get(r.action, r.action)
        subject = about.get((r.table_name, r.record_id or ""), "")
        details = []
        for field, old, new in _pairs(r.changes):
            if subject and subject in (old, new):
                continue                # already in the sentence
            o, n = _show(field, old, names), _show(field, new, names)
            if (o is None and n is None) or o == n:
                if not (o == n and o is not None):
                    continue
                o = None                # unchanged, but worth naming (a reference)
            details.append({"field": field.replace("_", " "), "old": o, "new": n})
        at = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
        entries.append({
            "id": r.id, "at": at.isoformat(), "who": who, "user_id": r.user_id,
            "did": did, "thing": _THING.get(r.table_name, r.table_name.replace("_", " ")),
            "about": subject,
            "details": details, "action": r.action, "table": r.table_name,
        })
    return {"entries": entries, "next": rows[-1].id if more else None}
