"""Assemble terminal reports into plain dicts, one for each student.

Shared by the on-screen/parent JSON endpoint and the PDF generator so both
always show identical numbers. A whole class is read in the same few queries
as one child: a query for each child made printing a class take a minute.
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.school import School, bands_for_category
from app.models.student import Student
from app.models.academics import Term, ClassArm, SchoolClass, Subject, AcademicSession
from app.models.results import AssessmentComponent, StudentRating, SubjectResult, TermResult


def _grading_key(bands: list[dict]) -> list[dict]:
    """Turn the school's grade bands into a printable key with ranges, e.g.
    A1 75-100 Excellent, B2 70-74 Very Good, ... (highest band first)."""
    hi_low = sorted(bands, key=lambda b: b["min"], reverse=True)
    key = []
    for i, b in enumerate(hi_low):
        upper = 100 if i == 0 else hi_low[i - 1]["min"] - 1
        key.append({"grade": b["grade"], "min": b["min"], "max": upper,
                    "remark": b.get("remark", "")})
    return key


async def build_report_data(db: AsyncSession, school_id: str,
                            student_id: str, term_id: str) -> dict | None:
    student = await db.get(Student, student_id)
    if not student or student.school_id != school_id:
        return None
    cards = await build_reports(db, school_id, [student], term_id)
    return cards[0] if cards else None


async def build_reports(db: AsyncSession, school_id: str,
                        students: list[Student], term_id: str) -> list[dict]:
    """The reports of students who are all in the same class, in the order
    given. A child with no computed result for the term is left out."""
    ids = [s.id for s in students]
    results = {r.student_id: r for r in (await db.execute(select(TermResult).where(
        TermResult.school_id == school_id,
        TermResult.student_id.in_(ids),
        TermResult.term_id == term_id))).scalars().all()}
    students = [s for s in students if s.id in results]
    if not students:
        return []
    ids = [s.id for s in students]

    school = await db.get(School, school_id)
    term = await db.get(Term, term_id)
    arm_id = students[0].current_arm_id
    arm = await db.get(ClassArm, arm_id) if arm_id else None
    klass = await db.get(SchoolClass, arm.class_id) if arm else None

    components = (await db.execute(select(AssessmentComponent).where(
        AssessmentComponent.school_id == school_id).order_by(
        AssessmentComponent.sequence))).scalars().all()

    subjects: dict[str, list[SubjectResult]] = {}
    for sr in (await db.execute(select(SubjectResult).where(
            SubjectResult.school_id == school_id,
            SubjectResult.student_id.in_(ids),
            SubjectResult.term_id == term_id))).scalars().all():
        subjects.setdefault(sr.student_id, []).append(sr)

    subj_names = {s.id: (s.name, s.code) for s in (await db.execute(
        select(Subject).where(Subject.school_id == school_id))).scalars().all()}

    # ---- cumulative session result (third term only) ----
    # On the final term's card, show how the student did across the whole
    # session: each term's average, the cumulative average, and the cumulative
    # position in the class. Computed live from the three terms' results.
    third = None
    term_name = str(getattr(term.name, "value", term.name)) if term else ""
    if term and term_name == "third" and arm:
        session_terms = (await db.execute(select(Term).where(
            Term.school_id == school_id,
            Term.session_id == term.session_id))).scalars().all()
        order = {"first": 1, "second": 2, "third": 3}
        session_terms.sort(key=lambda t: order.get(
            str(getattr(t.name, "value", t.name)), 9))
        term_ids = [t.id for t in session_terms]

        # every term result in this arm for the session, grouped by student
        all_trs = (await db.execute(select(TermResult).where(
            TermResult.school_id == school_id,
            TermResult.arm_id == arm.id,
            TermResult.term_id.in_(term_ids)))).scalars().all()
        by_student: dict[str, dict[str, float]] = {}
        for r in all_trs:
            by_student.setdefault(r.student_id, {})[r.term_id] = r.average

        def cum_avg(avgs: dict[str, float]) -> float:
            vals = [avgs[t] for t in term_ids if t in avgs]
            return round(sum(vals) / len(vals), 2) if vals else 0.0

        # rank every student in the arm by cumulative average
        ranking = sorted(((sid, cum_avg(a)) for sid, a in by_student.items()),
                         key=lambda x: x[1], reverse=True)
        ladder = []
        if klass:
            ladder = sorted((await db.execute(select(SchoolClass).where(
                SchoolClass.school_id == school_id,
                SchoolClass.deleted_at.is_(None)))).scalars().all(),
                key=lambda c: (c.level_order, c.name))
        third = {"by_student": by_student, "ranking": ranking, "ladder": ladder,
                 "terms": session_terms, "average": cum_avg,
                 "session": sessn.name if (sessn := await db.get(
                     AcademicSession, term.session_id)) else ""}

    # attendance for the term — parents look for this as closely as the marks.
    # Counted in sessions (morning + afternoon): "Times School Opened" is every
    # non-holiday session, "Times Present" counts present-or-late sessions, and
    # "Times Absent" the rest. Bounded by the term's dates when the school has
    # set them; otherwise every record for the student is counted.
    from app.models.attendance import Attendance, PRESENT_LIKE, SessionStatus
    att_stmt = select(Attendance).where(Attendance.school_id == school_id,
                                        Attendance.student_id.in_(ids))
    if term and term.start_date:
        att_stmt = att_stmt.where(Attendance.date >= term.start_date)
    if term and term.end_date:
        att_stmt = att_stmt.where(Attendance.date <= term.end_date)
    registers: dict[str, list[Attendance]] = {}
    for r in (await db.execute(att_stmt)).scalars().all():
        registers.setdefault(r.student_id, []).append(r)

    cat = str(getattr(klass, "category", None) or "").split(".")[-1].lower()
    is_lower = cat in ("nursery", "primary")
    # nursery/primary report cards can omit competitive positions when the
    # school prefers not to rank young pupils
    show_positions = not (is_lower and not school.rank_nursery_primary)
    session = await db.get(AcademicSession, term.session_id) if term else None
    ratings = {r.student_id: r for r in (await db.execute(select(StudentRating).where(
        StudentRating.student_id.in_(ids),
        StudentRating.term_id == term_id))).scalars().all()}
    title_label = {"nursery": "NURSERY REPORT CARD",
                   "primary": "PRIMARY REPORT CARD"}.get(cat, "STUDENT REPORT CARD")

    cards = []
    for student in students:
        tr = results[student.id]
        rating = ratings.get(student.id)
        rows = []
        # the same order on every child's card, so two cards can be compared
        for name, sr in sorted(((subj_names.get(r.subject_id, ("Unknown", None))[0], r)
                                for r in subjects.get(student.id, [])),
                               key=lambda pair: pair[0].lower()):
            rows.append({
                "subject": name,
                "breakdown": sr.breakdown,
                "total": sr.total,
                "grade": sr.grade,
                "remark": sr.remark,
                "class_average": sr.class_average,
                "class_highest": sr.class_highest,
                "class_lowest": sr.class_lowest,
                "position": sr.subject_position,
            })

        cumulative = None
        if third:
            by_student, ranking, ladder = third["by_student"], third["ranking"], third["ladder"]
            session_terms, cum_avg = third["terms"], third["average"]
            position = next((i + 1 for i, (sid, _) in enumerate(ranking)
                             if sid == student.id), 0)

            mine = by_student.get(student.id, {})
            per_term = [{
                "term": str(getattr(t.name, "value", t.name)).title(),
                "average": mine.get(t.id),
            } for t in session_terms]

            # promotion outcome (Nigerian standard: promote if the year's average
            # reaches the pass mark; the student in the highest class graduates). The
            # admin's promotion run is authoritative; this is the card's statement.
            PASS_MARK = 40.0
            my_cum = cum_avg(mine)
            promotion = None
            if klass:
                steps = [c.id for c in ladder]
                idx = steps.index(klass.id) if klass.id in steps else -1
                nxt = ladder[idx + 1] if 0 <= idx < len(ladder) - 1 else None
                if not mine:
                    promotion = {"action": "pending", "label": "Awaiting complete results"}
                elif nxt is None:
                    promotion = {"action": "graduate", "label": "Graduates — completed the highest class"}
                elif my_cum >= PASS_MARK:
                    promotion = {"action": "promote", "label": f"Promoted to {nxt.name}"}
                else:
                    promotion = {"action": "repeat", "label": f"To repeat {klass.name}"}

            cumulative = {
                "session": third["session"],
                "per_term": per_term,
                "cumulative_average": cum_avg(mine),
                "cumulative_position": position,
                "class_size": len(by_student),
                "promotion": promotion,
            }

        opened = present = absent = late = 0
        for r in registers.get(student.id, []):
            for st in (r.morning_status, r.afternoon_status):
                v = st.value if hasattr(st, "value") else str(st)
                if v == SessionStatus.HOLIDAY.value:
                    continue  # non-school session — excluded from Times School Opened
                opened += 1
                if v in PRESENT_LIKE:
                    present += 1
                else:
                    absent += 1
                if v == SessionStatus.LATE.value:
                    late += 1
        attendance = {
            # sessions, not days — labelled "Times school opened" on the card
            "days_recorded": opened,
            "present": present,
            "absent": absent,
            "late": late,
            # the figure a parent actually reads
            "percentage": round(present / opened * 100, 1) if opened else None,
        }

        cards.append({
            "show_positions": show_positions,
            "title_label": title_label,
            "school": {"name": school.name, "address": school.address,
                       "state": school.state, "color": school.primary_color,
                       "logo_url": school.logo_url,
                       "signature_url": school.signature_url,
                       "stamp_url": school.stamp_url,
                       "principal_name": school.principal_name},
            "student": {"name": f"{student.first_name} {student.last_name}",
                        "admission_number": student.admission_number,
                        "class": (klass.name if klass else "") + (f" {arm.name}" if arm else "")},
            "term": {"name": term.name if term else "",
                     "session": session.name if session else "",
                     "next_term_begins": f"{term.next_term_begins.day} {term.next_term_begins:%B %Y}" if term and term.next_term_begins else None},
            "components": [{"name": c.name, "max": c.max_score} for c in components],
            "grading_key": _grading_key(bands_for_category(
                school.grading_config, klass.category if klass else None)),
            "subjects": rows,
            "summary": {"grand_total": tr.grand_total, "average": tr.average,
                        "subjects_count": tr.subjects_count,
                        "position": tr.overall_position, "class_size": tr.class_size,
                        "class_average": tr.class_average},
            "attendance": attendance,
            "cumulative": cumulative,
            "affective": rating.affective if rating else {},
            "psychomotor": rating.psychomotor if rating else {},
            "comments": {"form_teacher": tr.form_teacher_comment,
                         "principal": tr.principal_comment},
            "published": tr.is_published,
        })
    return cards
