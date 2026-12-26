"""Bulk student onboarding — the migration on-ramp from paper/Excel to Fiyox.

Accepts a CSV or XLSX upload, validates each row, resolves (or optionally
auto-creates) the class + arm, and inserts students with authorship + audit.
Returns a per-row report so an admin can fix a spreadsheet and re-upload.
Supports dry_run to preview without writing anything.
"""
import csv
import io
import re
import uuid
import zipfile
from datetime import date, datetime
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.academics import SchoolClass, ClassArm, ClassCategory, infer_level
from app.models.student import Student, Gender
from app.services.audit import record_audit

REQUIRED = ["admission_number", "first_name", "last_name", "gender"]
TEMPLATE_HEADERS = [
    "admission_number", "first_name", "last_name", "other_names",
    "gender", "class", "arm", "date_of_birth", "date_admitted",
]


MAX_ROWS = 3000

# what schools already call these columns in their own lists
ALIASES = {
    "admission_no": "admission_number", "admission_num": "admission_number",
    "adm_no": "admission_number", "adm_number": "admission_number",
    "admission": "admission_number", "reg_no": "admission_number",
    "firstname": "first_name", "given_name": "first_name",
    "surname": "last_name", "lastname": "last_name", "family_name": "last_name",
    "middle_name": "other_names", "other_name": "other_names", "othernames": "other_names",
    "sex": "gender", "class_name": "class", "class_arm": "arm",
    "dob": "date_of_birth", "birth_date": "date_of_birth", "birthday": "date_of_birth",
    "admission_date": "date_admitted", "date_of_admission": "date_admitted",
}


def _normalize(h: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", str(h or "").lower()).strip("_")
    return ALIASES.get(key, key)


def _squash(name: str) -> str:
    """'JSS 1', 'jss1' and 'JSS-1' are the same class."""
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def _cell(v) -> str:
    """An Excel cell as the text a person sees in it."""
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def parse_upload(filename: str, content: bytes) -> list[dict]:
    """Return a list of row dicts keyed by normalized headers, for CSV or XLSX."""
    name = (filename or "").lower()
    if name.endswith(".csv") or name.endswith(".txt"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252", errors="replace")   # Excel's plain CSV
        reader = csv.DictReader(io.StringIO(text))
        return [{_normalize(k): (v.strip() if isinstance(v, str) else v)
                 for k, v in row.items()} for row in reader]
    if name.endswith(".xlsx"):
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except (zipfile.BadZipFile, KeyError, OSError, ValueError):
            raise ValueError("This file could not be opened. Save it again as an Excel "
                             "workbook (.xlsx) and try once more.")
        ws = wb.worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [_normalize(str(h)) for h in rows[0]]
        out = []
        for r in rows[1:]:
            if not any(_cell(c) for c in r):
                continue
            out.append({headers[i]: _cell(v)
                        for i, v in enumerate(r) if i < len(headers)})
        return out
    raise ValueError("Unsupported file type. Upload an Excel workbook (.xlsx) or a .csv file.")


def _gender(raw: str) -> Gender | None:
    v = (raw or "").strip().lower()
    if v in ("m", "male"):
        return Gender.MALE
    if v in ("f", "female"):
        return Gender.FEMALE
    return None


def _parse_date(raw: str) -> date | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _infer_category(class_name: str) -> tuple[ClassCategory, int]:
    """Guess (category, level_order) from a Nigerian class name.

    Thin wrapper over the canonical inference so the importer and quick-setup
    stay in step (nursery/primary/junior/senior + the UBE 'Basic' scale).
    """
    return infer_level(class_name)


async def _school_classes(db, school_id) -> dict[str, SchoolClass]:
    rows = (await db.execute(select(SchoolClass).where(
        SchoolClass.school_id == school_id,
        SchoolClass.deleted_at.is_(None)))).scalars().all()
    return {_squash(k.name): k for k in rows}


async def _resolve_arm(db, school_id, class_name, arm_name, auto_create, cache, classes):
    """Return (arm_id, error, created_class, created_arm)."""
    class_name = (class_name or "").strip()
    arm_name = (arm_name or "").strip()
    if not class_name:
        return None, "missing class", False, False
    # "JSS1 A" typed into the class column, with nothing in the arm column
    if not arm_name and _squash(class_name) not in classes:
        head, _, tail = class_name.rpartition(" ")
        if head and _squash(head) in classes:
            class_name, arm_name = head, tail
    arm_name = arm_name or "A"

    key = (_squash(class_name), _squash(arm_name))
    if key in cache:
        return cache[key], None, False, False

    klass = classes.get(_squash(class_name))
    created_class = False
    if not klass:
        if not auto_create:
            return None, f"no class called '{class_name}' in this school", False, False
        cat, order = _infer_category(class_name)
        klass = SchoolClass(school_id=school_id, name=class_name,
                            category=cat, level_order=order)
        db.add(klass)
        await db.flush()
        classes[_squash(class_name)] = klass
        created_class = True

    arms = (await db.execute(select(ClassArm).where(
        ClassArm.school_id == school_id, ClassArm.class_id == klass.id,
        ClassArm.deleted_at.is_(None)))).scalars().all()
    arm = next((a for a in arms if _squash(a.name) == _squash(arm_name)), None)
    created_arm = False
    if not arm:
        if not auto_create:
            return None, f"{klass.name} has no arm '{arm_name}'", False, False
        arm = ClassArm(school_id=school_id, class_id=klass.id, name=arm_name)
        db.add(arm)
        await db.flush()
        created_arm = True

    cache[key] = arm.id
    return arm.id, None, created_class, created_arm


async def import_students(db: AsyncSession, school_id: str, user_id: str,
                          rows: list[dict], *, auto_create: bool = True,
                          dry_run: bool = False, ip: str | None = None) -> dict:
    # existing admission numbers for duplicate detection
    existing = set((await db.execute(select(Student.admission_number).where(
        Student.school_id == school_id))).scalars().all())

    results = []
    created = skipped = errored = 0
    created_classes = created_arms = 0
    arm_cache: dict = {}
    seen_in_file: set = set()
    classes = await _school_classes(db, school_id)

    for i, row in enumerate(rows, start=2):  # row 1 = header
        adm = (row.get("admission_number") or "").strip()
        missing = [f for f in REQUIRED if not (row.get(f) or "").strip()]
        if missing:
            errored += 1
            results.append({"row": i, "admission_number": adm,
                            "status": "error", "reason": f"missing: {', '.join(missing)}".replace("_", " ")})
            continue

        gender = _gender(row.get("gender"))
        if gender is None:
            errored += 1
            results.append({"row": i, "admission_number": adm,
                            "status": "error", "reason": "gender must be male/female"})
            continue

        if adm in existing or adm in seen_in_file:
            skipped += 1
            results.append({"row": i, "admission_number": adm,
                            "status": "skipped", "reason": ("this admission number is already in Fiyox" if adm in existing
                                       else "this admission number appears twice in the file")})
            continue

        arm_id, err, cc, ca = await _resolve_arm(
            db, school_id, row.get("class"), row.get("arm"), auto_create, arm_cache,
            classes)
        if err:
            errored += 1
            results.append({"row": i, "admission_number": adm,
                            "status": "error", "reason": err})
            continue
        created_classes += int(cc)
        created_arms += int(ca)

        seen_in_file.add(adm)
        dates, warning = {}, []
        for field, label in (("date_of_birth", "date of birth"),
                             ("date_admitted", "admission date")):
            raw = (row.get(field) or "").strip()
            dates[field] = _parse_date(raw)
            if raw and dates[field] is None:
                warning.append(f"{label} '{raw}' was not understood and will be left empty")
        if not dry_run:
            student = Student(
                id=str(uuid.uuid4()), school_id=school_id, admission_number=adm,
                first_name=row["first_name"].strip(), last_name=row["last_name"].strip(),
                other_names=(row.get("other_names") or "").strip() or None,
                gender=gender, current_arm_id=arm_id,
                date_of_birth=dates["date_of_birth"],
                date_admitted=dates["date_admitted"],
                created_by=user_id)
            db.add(student)     # written together at the end: a class list is one save
            await record_audit(db, school_id=school_id, user_id=user_id, action="create",
                               table_name="students", record_id=student.id,
                               changes={"source": {"old": None, "new": "bulk_import"},
                                        "admission_number": {"old": None, "new": adm}},
                               ip_address=ip)
        created += 1
        results.append({"row": i, "admission_number": adm, "status": "created",
                        "reason": "; ".join(warning)})

    if dry_run:
        await db.rollback()
    else:
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise ValueError("Someone added one of these students at the same moment. "
                             "Nothing was imported. Check the file again and retry.")

    return {
        "dry_run": dry_run,
        "total_rows": len(rows),
        "created": created, "skipped": skipped, "errors": errored,
        "classes_created": created_classes, "arms_created": created_arms,
        "results": results,
    }


def template_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(TEMPLATE_HEADERS)
    w.writerow(["GSS/25/101", "Blessing", "Adewale", "", "female",
                "JSS1", "A", "2012-05-14", "2025-09-15"])
    w.writerow(["GSS/25/102", "Emeka", "Okonkwo", "Chidi", "male",
                "SS2", "B", "2009-11-02", "2025-09-15"])
    return buf.getvalue()


def template_xlsx() -> bytes:
    """A workbook to fill in: an empty list, so no example pupil is ever imported
    by mistake, and a second sheet that explains each column."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = "Students"
    ws.append(["Admission number", "First name", "Last name", "Other names",
               "Gender", "Class", "Arm", "Date of birth", "Date admitted"])
    for i, width in enumerate((18, 16, 16, 16, 10, 10, 8, 15, 15), start=1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0B1F3A")
        ws.column_dimensions[cell.column_letter].width = width
    ws.freeze_panes = "A2"
    gender = DataValidation(type="list", formula1='"Male,Female"', allow_blank=True)
    ws.add_data_validation(gender)
    gender.add("E2:E1001")
    for row in ws.iter_rows(min_row=2, max_row=1001, min_col=1, max_col=9):
        row[0].number_format = "@"           # keeps 001 as 001
        row[7].number_format = row[8].number_format = "yyyy-mm-dd"

    guide = wb.create_sheet("How to fill it in")
    for line in (
        ("Column", "Needed?", "What to type"),
        ("Admission number", "Yes", "Each one must be different, for example FAD/26/001"),
        ("First name", "Yes", "Aisha"),
        ("Last name", "Yes", "Bello"),
        ("Other names", "No", "Leave empty if there are none"),
        ("Gender", "Yes", "Male or Female"),
        ("Class", "Yes", "As it is named in Fiyox, for example JSS1 or Primary 3"),
        ("Arm", "No", "A, B, Gold. Empty means A"),
        ("Date of birth", "No", "2014-05-14 or 14/05/2014 (day first)"),
        ("Date admitted", "No", "The same way as the date of birth"),
    ):
        guide.append(line)
    for cell in guide[1]:
        cell.font = Font(bold=True)
    for col, width in (("A", 20), ("B", 10), ("C", 60)):
        guide.column_dimensions[col].width = width

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
