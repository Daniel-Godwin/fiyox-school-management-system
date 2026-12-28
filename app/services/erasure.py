"""Permanent deletion of a school's records after it leaves.

The pilot agreement promises a school that its records are deleted when it
goes. Closing a school (offboarding) only blocks sign-in; this removes the data.

Design decisions:
* The tables are found from the models, not listed by hand: every table with a
  school_id column is cleared. A new module is covered the day it is added.
* There is a waiting period after closing, enforced here and not only on screen.
* One transaction. Either everything goes or nothing does.
* What survives is one platform-level audit row: the school's name, the dates
  and how many records were deleted from each table. It holds no pupil, parent
  or staff details, and it is the evidence behind the written confirmation.
* Backups are separate. They age out on their own schedule (docs/BACKUPS.md),
  and a restored backup must have later deletions applied again.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import Table, delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Base, Role, School, User
from app.services.audit import record_audit

ERASE_ACTION = "erase"

# time to notice a mistake, or for the school to change its mind
ERASE_WAIT = timedelta(days=7)


class EraseError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def school_owned_tables() -> list[Table]:
    """Every table holding school records, children before the parents they
    reference, so foreign keys stay satisfied at each step."""
    return [t for t in reversed(Base.metadata.sorted_tables) if "school_id" in t.c]


def erasable_from(school: School) -> datetime:
    closed = school.deleted_at
    if closed.tzinfo is None:      # SQLite hands back naive UTC times
        closed = closed.replace(tzinfo=timezone.utc)
    return closed + ERASE_WAIT


async def _count_records(db: AsyncSession, school_id: str) -> int:
    total = 0
    for table in school_owned_tables():
        total += (await db.execute(select(func.count()).select_from(table).where(
            table.c.school_id == school_id))).scalar_one()
    return total


async def closed_schools(db: AsyncSession) -> list[dict]:
    schools = (await db.execute(select(School).where(
        School.deleted_at.isnot(None)).order_by(School.deleted_at))).scalars().all()
    return [{"id": s.id, "name": s.name, "slug": s.slug,
             "closed_at": s.deleted_at.isoformat(),
             "erasable_from": erasable_from(s).isoformat(),
             "erasable": datetime.now(timezone.utc) >= erasable_from(s),
             "records": await _count_records(db, s.id)} for s in schools]


async def erased_schools(db: AsyncSession) -> list[dict]:
    rows = (await db.execute(select(AuditLog).where(
        AuditLog.action == ERASE_ACTION, AuditLog.school_id.is_(None),
    ).order_by(AuditLog.created_at.desc()))).scalars().all()
    return [{"id": r.record_id, "name": r.changes["school"],
             "closed_at": r.changes["closed_at"],
             "erased_at": r.created_at.isoformat(),
             "records": sum(r.changes["records_deleted"].values())} for r in rows]


async def erase_school_records(
    db: AsyncSession, *, school_id: str, confirm_name: str,
    owner_id: str, ip_address: str | None,
) -> dict:
    # the row lock makes a double click wait, then find the school gone
    school = (await db.execute(select(School).where(
        School.id == school_id).with_for_update())).scalars().first()
    if not school:
        raise EraseError(404, "School not found")
    if school.deleted_at is None:
        raise EraseError(409, "Close the school first. Only a closed school's "
                              "records can be deleted.")
    if datetime.now(timezone.utc) < erasable_from(school):
        raise EraseError(409, f"A closed school's records are kept for {ERASE_WAIT.days} "
                              "days in case of a mistake. Nothing was deleted.")
    if confirm_name.strip().casefold() != school.name.strip().casefold():
        raise EraseError(400, "The name does not match, so nothing was deleted.")

    # a platform owner's account must never go with a school's
    owner_inside = (await db.execute(select(User.id).where(
        User.school_id == school_id, User.role == Role.SUPER_ADMIN))).first()
    if owner_inside:
        raise EraseError(409, "A platform owner account is attached to this "
                              "school. Detach it before deleting the records.")

    name, closed_at = school.name, school.deleted_at.isoformat()
    deleted: dict[str, int] = {}
    try:
        # payments and the audit log refuse deletion in the database itself; this
        # lifts the guard for this one transaction (see the money_guards migration)
        if db.get_bind().dialect.name == "postgresql":
            await db.execute(text("SELECT set_config('fiyox.erasing', 'on', true)"))
        for table in school_owned_tables():
            result = await db.execute(
                delete(table).where(table.c.school_id == school_id))
            if result.rowcount:
                deleted[table.name] = result.rowcount
        await db.execute(delete(School.__table__).where(School.id == school_id))
    except IntegrityError as e:
        raise EraseError(409, "Another school's record points at this one, so "
                              "nothing was deleted. Ask support to look.") from e

    # school_id stays empty: this row belongs to the platform, not the school
    await record_audit(
        db, school_id=None, user_id=owner_id, action=ERASE_ACTION,
        table_name="schools", record_id=school_id,
        changes={"school": name, "closed_at": closed_at, "records_deleted": deleted},
        ip_address=ip_address)
    await db.commit()
    return {"id": school_id, "name": name, "closed_at": closed_at,
            "erased_at": datetime.now(timezone.utc).isoformat(),
            "records": sum(deleted.values())}
