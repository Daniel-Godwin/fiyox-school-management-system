"""Finding questions in the bank, and the pictures that go with them."""
import io

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academics import ClassArm
from app.models.cbt import Q_THEORY, DIFFICULTIES, CBTBankQuestion, CBTExam, CBTImage
from app.services.photos import MAX_BYTES, MAX_PIXELS, data_uri

ALL_CLASSES = "all"         # questions kept for every class
OBJECTIVE = "objective"     # every kind that Fiyox marks by itself
WIDE, TALL = 900, 700       # as large as a phone or a printed page needs
LIGHT = 45_000              # what a picture should weigh, in bytes


def bank_where(school_id: str, subject_id=None, class_id=None, term=None, topics=None,
               difficulty=None, kind=None, search=None, only_class: bool = False,
               active: bool = False) -> list:
    """One set of conditions for listing, counting and drawing, so the number a
    teacher sees is the number a test can draw from.

    A class gets its own questions and those kept for all classes; `only_class`
    leaves the second kind out. A term works the same way."""
    q = CBTBankQuestion
    out = [q.school_id == school_id, q.deleted_at.is_(None)]
    if active:
        out.append(q.active.is_(True))
    if subject_id:
        out.append(q.subject_id == subject_id)
    if class_id == ALL_CLASSES:
        out.append(q.class_id.is_(None))
    elif class_id:
        out.append(q.class_id == class_id if only_class
                   else or_(q.class_id == class_id, q.class_id.is_(None)))
    if term:
        out.append(q.term_name == term if only_class
                   else or_(q.term_name == term, q.term_name.is_(None)))
    if topics:
        out.append(q.topic.in_(topics))
    if difficulty:
        out.append(q.difficulty == difficulty)
    if kind == OBJECTIVE:
        out.append(q.type != Q_THEORY)
    elif kind:
        out.append(q.type == kind)
    if search and search.strip():
        word = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        out.append(or_(q.text.ilike(f"%{word}%", escape="\\"), q.topic.ilike(f"%{word}%", escape="\\")))
    return out


async def exam_bank(db: AsyncSession, ex: CBTExam, topics=None, term=None) -> list:
    """The conditions for the questions this test may use: its subject, its
    class, and the topics and term the teacher chose. Theory is only ever added
    by hand: nobody should find marking to do that they did not ask for."""
    arm = await db.get(ClassArm, ex.arm_id)
    return bank_where(ex.school_id, ex.subject_id, arm.class_id if arm else None,
                      term if term is not None else ex.pool_term,
                      topics if topics is not None else ex.pool_topics, kind=OBJECTIVE, active=True)


async def bank_counts(db: AsyncSession, where: list) -> dict:
    """How many of each difficulty, and what a question is worth on average."""
    q = CBTBankQuestion
    rows = (await db.execute(select(q.difficulty, func.count(q.id), func.sum(q.marks))
                             .where(*where).group_by(q.difficulty))).all()
    counts = {d: 0 for d in DIFFICULTIES}
    n = total = 0
    for diff, cnt, marks in rows:
        if diff in counts:
            counts[diff] = cnt
        n, total = n + cnt, total + float(marks or 0)
    counts["avg_marks"] = total / n if n else 1.0
    return counts


def same_words(text: str) -> str:
    """For spotting a question that is there already."""
    return " ".join((text or "").lower().split()).rstrip(" ?.:")


# ------------------------------------------------------------------ pictures
async def to_question_picture(file: UploadFile) -> bytes:
    """A small, clean WebP: opened and drawn again, never kept as sent."""
    raw = await file.read(MAX_BYTES + 1)
    if not raw:
        raise HTTPException(400, "The file is empty")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "That picture is over 5 MB. Please choose a smaller one.")
    try:
        pic = Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP"))
        if pic.width * pic.height > MAX_PIXELS:
            raise HTTPException(413, "That picture is too large. Please choose a smaller one.")
        pic = ImageOps.exif_transpose(pic).convert("RGBA")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError,
            Image.DecompressionBombError) as e:
        raise HTTPException(400, "That file is not a picture Fiyox can read. Please use a "
                                 "JPEG, PNG or WebP.") from e
    pic.thumbnail((WIDE, TALL), Image.Resampling.LANCZOS)
    page = Image.new("RGB", pic.size, "white")
    page.paste(pic, mask=pic.getchannel("A"))
    # a whole class downloads this at once: give up some sharpness before size
    for quality, scale in ((80, 1), (65, 1), (50, 1), (50, 0.75), (40, 0.6)):
        out = io.BytesIO()
        size = (max(1, round(page.width * scale)), max(1, round(page.height * scale)))
        (page if scale == 1 else page.resize(size, Image.Resampling.LANCZOS)).save(
            out, "WEBP", quality=quality, method=6)
        if out.tell() <= LIGHT:
            break
    return out.getvalue()


async def pictures(db: AsyncSession, school_id: str, ids) -> dict[str, str]:
    """The pictures with these ids, ready for the screen."""
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {i.id: data_uri(i.image, i.mime) for i in (await db.execute(select(CBTImage).where(
        CBTImage.school_id == school_id, CBTImage.id.in_(ids)))).scalars()}


async def assert_pictures(db: AsyncSession, school_id: str, *ids) -> None:
    want = {i for i in ids if i}
    if want and len((await db.execute(select(CBTImage.id).where(
            CBTImage.school_id == school_id, CBTImage.id.in_(want)))).all()) != len(want):
        raise HTTPException(422, "That picture is no longer here. Add it again.")
