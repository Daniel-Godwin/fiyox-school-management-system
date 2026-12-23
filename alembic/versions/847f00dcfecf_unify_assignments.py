"""Unify teaching assignments: kind, session, effective dates, form-master rows.

Phase 3 of the teacher-access security audit (resolves F7/F8).

- ``kind`` distinguishes subject-teacher rows from form-master rows.
- ``session_id`` binds an assignment to an academic session so that last
  session's teachers don't keep this session's classes. Existing rows are
  backfilled to each school's current session.
- ``starts_on`` / ``ends_on`` optionally bound an assignment to a date window.
- ``subject_id`` becomes nullable (form-master rows carry no subject).
- Form masters recorded today in ``class_arms.form_teacher_id`` are backfilled
  as ``kind='form_master'`` rows (the column stays as the back-compat pointer).
- Partial unique indexes stop duplicate active assignments at the DB level.

Reversible: downgrade deletes the form-master rows and drops the new columns,
restoring the original three-column shape.

Revision ID: 847f00dcfecf
Revises: a0b1c2d3e4f5
Create Date: 2026-12-24
"""
import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "847f00dcfecf"
down_revision: Union[str, None] = "a0b1c2d3e4f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# current session per school (aggregate → always exactly one row, NULL if none)
_CURRENT_SESSION = (
    "SELECT MIN(a.id) FROM academic_sessions a "
    "WHERE a.school_id = :school AND a.is_current AND a.deleted_at IS NULL"
)


def upgrade() -> None:
    # 1. New columns + make subject_id nullable (one batch = one SQLite recreate).
    with op.batch_alter_table("teaching_assignments", schema=None) as b:
        b.add_column(sa.Column(
            "kind", sa.String(length=20), nullable=False,
            server_default="subject_teacher"))
        b.add_column(sa.Column("session_id", sa.String(length=36), nullable=True))
        b.add_column(sa.Column("starts_on", sa.Date(), nullable=True))
        b.add_column(sa.Column("ends_on", sa.Date(), nullable=True))
        b.alter_column("subject_id", existing_type=sa.String(length=36),
                       nullable=True)
        b.create_foreign_key("fk_teaching_assignments_session_id",
                             "academic_sessions", ["session_id"], ["id"])

    bind = op.get_bind()
    now = datetime.now(timezone.utc)

    # 2. Backfill existing rows to their school's current session.
    op.execute(
        "UPDATE teaching_assignments SET session_id = ("
        "SELECT MIN(a.id) FROM academic_sessions a "
        "WHERE a.school_id = teaching_assignments.school_id "
        "AND a.is_current AND a.deleted_at IS NULL) "
        "WHERE session_id IS NULL AND deleted_at IS NULL")

    # 3. Backfill form-master rows from class_arms.form_teacher_id.
    arms = bind.execute(sa.text(
        "SELECT id AS arm_id, school_id, form_teacher_id FROM class_arms "
        "WHERE form_teacher_id IS NOT NULL AND deleted_at IS NULL"
    )).mappings().all()
    for arm in arms:
        exists = bind.execute(sa.text(
            "SELECT 1 FROM teaching_assignments WHERE school_id = :school "
            "AND arm_id = :arm AND kind = 'form_master' "
            "AND deleted_at IS NULL LIMIT 1"
        ), {"school": arm["school_id"], "arm": arm["arm_id"]}).scalar()
        if exists:
            continue
        sess = bind.execute(
            sa.text(_CURRENT_SESSION), {"school": arm["school_id"]}).scalar()
        bind.execute(sa.text(
            "INSERT INTO teaching_assignments "
            "(id, school_id, teacher_id, subject_id, arm_id, kind, session_id, "
            " starts_on, ends_on, created_at, updated_at) VALUES "
            "(:id, :school, :teacher, NULL, :arm, 'form_master', :sess, "
            " NULL, NULL, :now, :now)"
        ), {
            "id": str(uuid.uuid4()),
            "school": arm["school_id"], "teacher": arm["form_teacher_id"],
            "arm": arm["arm_id"], "sess": sess, "now": now,
        })

    # 4. Soft-delete any pre-existing duplicate active rows so the unique
    #    indexes below can be created (keep the earliest of each group).
    _dedupe(bind, now,
            group="school_id, teacher_id, subject_id, arm_id, session_id",
            where="kind = 'subject_teacher'")
    _dedupe(bind, now, group="school_id, arm_id, session_id",
            where="kind = 'form_master'")

    # 5. Partial unique indexes (one active subject-teacher per subject+arm+
    #    session; one active form master per arm+session).
    op.create_index(
        "uq_ta_subject_active", "teaching_assignments",
        ["school_id", "teacher_id", "subject_id", "arm_id", "session_id"],
        unique=True,
        sqlite_where=sa.text("kind = 'subject_teacher' AND deleted_at IS NULL"),
        postgresql_where=sa.text("kind = 'subject_teacher' AND deleted_at IS NULL"))
    op.create_index(
        "uq_ta_formmaster_active", "teaching_assignments",
        ["school_id", "arm_id", "session_id"],
        unique=True,
        sqlite_where=sa.text("kind = 'form_master' AND deleted_at IS NULL"),
        postgresql_where=sa.text("kind = 'form_master' AND deleted_at IS NULL"))


def _dedupe(bind, now, group: str, where: str) -> None:
    """Soft-delete all but the earliest active row within each duplicate group."""
    dupes = bind.execute(sa.text(
        f"SELECT {group}, MIN(created_at) AS keep_from, COUNT(*) AS n "
        f"FROM teaching_assignments WHERE {where} AND deleted_at IS NULL "
        f"GROUP BY {group} HAVING COUNT(*) > 1"
    )).mappings().all()
    cols = [c.strip() for c in group.split(",")]
    for d in dupes:
        conds, params = [], {"now": now}
        for c in cols:
            if d[c] is None:
                conds.append(f"{c} IS NULL")
            else:
                conds.append(f"{c} = :{c}")
                params[c] = d[c]
        clause = " AND ".join(conds)
        # keep the earliest row; soft-delete the rest
        rows = bind.execute(sa.text(
            f"SELECT id FROM teaching_assignments WHERE {where} "
            f"AND deleted_at IS NULL AND {clause} ORDER BY created_at ASC"
        ), params).scalars().all()
        for rid in rows[1:]:
            bind.execute(sa.text(
                "UPDATE teaching_assignments SET deleted_at = :now WHERE id = :id"
            ), {"now": now, "id": rid})


def downgrade() -> None:
    op.drop_index("uq_ta_formmaster_active", table_name="teaching_assignments")
    op.drop_index("uq_ta_subject_active", table_name="teaching_assignments")
    # Form-master rows have no subject; remove them before restoring NOT NULL.
    op.execute("DELETE FROM teaching_assignments WHERE kind = 'form_master'")
    with op.batch_alter_table("teaching_assignments", schema=None) as b:
        b.drop_constraint("fk_teaching_assignments_session_id", type_="foreignkey")
        b.alter_column("subject_id", existing_type=sa.String(length=36),
                       nullable=False)
        b.drop_column("ends_on")
        b.drop_column("starts_on")
        b.drop_column("session_id")
        b.drop_column("kind")
