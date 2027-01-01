"""Read CBT questions from Word, PDF, Excel, CSV or pasted text.

A document or pasted text looks like this (A) / A. / (A) all work, and options
may share a line):

    1. What is 2 + 2?  [easy] [2 marks] [topic: Addition]
    A) 3   B) 4   C) 5
    Answer: B

Several correct letters ("Answer: A, C") make a multiple-answer question,
True/False options a true-or-false one, and an answer without options a short
answer. [theory] after a question makes it one the teacher marks, with the
marking guide after "Answer:". A spreadsheet has one question a row, under the headings in COLUMNS.

Superscripts and subscripts in Word are kept as ^{2} and _{2}, the way Fiyox
writes them. Pictures and equations cannot be read: the question says so, and
the teacher adds them in the preview.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB

# "3.5 kg of rice" on a line of its own is not question 3
_Q_START = re.compile(r"^\s*(?:q(?:uestion)?\s*)?(\d{1,3})\s*(?:[\)\:]|\.(?!\d))\s*(.*)$", re.I)
_OPTION = re.compile(r"^\s*\(?([A-Ha-h](?=[\.\)])|[1-8](?=\)|\.(?!\d)))[\.\)]\s*(.+?)\s*$")
# several options on one line: "A) 3   B) 4   C) 5"
_NEXT_OPTION = re.compile(r"\s+(?=\(?[B-Hb-h][\.\)]\s*\S)")
_LETTERS = re.compile(r"^\(?[A-H1-8]\)?\.?(?:\s*(?:,|;|&|/|and|\s)\s*\(?[A-H1-8]\)?\.?)*$", re.I)
_LETTER_THEN_TEXT = re.compile(r"^\(?([A-H1-8])[\.\)]\s*\S", re.I)
LOST_PICTURE, LOST_EQUATION = "\ue000", "\ue001"       # marks left where one was
_ANSWER = re.compile(r"^\s*(?:ans(?:wer)?|correct(?:\s*answer)?|key|(?:marking\s*)?guide)\s*[:\-\.]?\s*(.+?)\s*$", re.I)
_DIFF = re.compile(r"[\[\(]\s*(easy|medium|hard)\s*[\]\)]", re.I)
_MARKS = re.compile(r"[\[\(]\s*(\d+(?:\.\d+)?)\s*(?:marks?|mks?|pts?|points?)\s*[\]\)]", re.I)
_THEORY = re.compile(r"[\[\(]\s*(theory|essay)\s*[\]\)]", re.I)
_TOPIC = re.compile(r"[\[\(]\s*topic\s*[:\-]\s*([^\]\)]+)[\]\)]", re.I)


@dataclass
class ParsedQuestion:
    text: str
    type: str
    options: list[dict]
    correct: object
    difficulty: str = "medium"
    topic: str = ""
    marks: float = 1.0
    issues: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "text": self.text, "type": self.type, "options": self.options,
            "correct": self.correct, "difficulty": self.difficulty,
            "topic": self.topic, "marks": self.marks, "issues": self.issues, "notes": self.notes,
        }


# -------------------------------------------------------------------- text
def _docx_text(data: bytes) -> str:
    from docx import Document
    from docx.text.paragraph import Paragraph
    try:
        doc = Document(io.BytesIO(data))
    except Exception as e:      # python-docx raises many kinds for a broken file
        raise ValueError("That Word file could not be opened. Save it again and retry.") from e
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    math = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"

    def words(p: Paragraph) -> str:
        out = []
        for r in p.iter_inner_content():
            for run in getattr(r, "runs", [r]):
                t = run.text
                if t.strip() and run.font.superscript:
                    t = f"^{{{t.strip()}}}"
                elif t.strip() and run.font.subscript:
                    t = f"_{{{t.strip()}}}"
                out.append(t)
        line = "".join(out)
        if p._p.find(f".//{math}t") is not None:
            line += " " + "".join(x.text or "" for x in p._p.iter(f"{math}t")) + LOST_EQUATION
        if p._p.find(f".//{w}drawing") is not None or p._p.find(f".//{w}pict") is not None:
            line += LOST_PICTURE
        return line

    # in the order of the page: a table in the middle belongs to its question
    lines = []
    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            lines.append(words(block))
        else:
            for row in block.rows:
                seen = []
                for cell in row.cells:                  # a merged cell comes twice
                    if cell._tc not in seen:
                        seen.append(cell._tc)
                        lines.extend(words(p) for p in cell.paragraphs)
    return "\n".join(lines)


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages[:60])
    except Exception as e:      # pypdf raises many kinds for a broken or locked file
        raise ValueError("That PDF could not be opened. It may be locked or damaged.") from e
    if not text.strip():
        raise ValueError("No text could be read from this PDF — it may be a "
                         "scan/image. Use a text PDF or a Word file.")
    return text


# ----------------------------------------------------------------- parsing
def parse_questions(text: str) -> list[ParsedQuestion]:
    # group lines into blocks, each beginning at a numbered question
    blocks: list[list[str]] = []
    cur: list[str] | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if _Q_START.match(line):
            cur = [line]
            blocks.append(cur)
        elif cur is not None:
            cur.append(line)
    return [_block_to_question(b) for b in blocks if any(s.strip() for s in b)]


def _block_to_question(lines: list[str]) -> ParsedQuestion:
    first = _Q_START.match(lines[0])
    options: list[str] = []
    markers: list[str] = []
    answer = ""
    tags = {"difficulty": "medium", "topic": "", "marks": 1.0, "theory": False}
    lost: list[str] = []

    def clean(s: str) -> str:
        if LOST_PICTURE in s:
            lost.append("This question had a picture. Add it here")
        if LOST_EQUATION in s:
            lost.append("Check the equation, it may not have been read well")
        s = s.replace(LOST_PICTURE, "").replace(LOST_EQUATION, "")
        for rx, key, make in ((_DIFF, "difficulty", str.lower), (_MARKS, "marks", float),
                              (_TOPIC, "topic", str.strip), (_THEORY, "theory", bool)):
            m = rx.search(s)
            if m:
                tags[key] = make(m.group(1))
                s = rx.sub("", s)
        return s.strip()

    stem = [clean(first.group(2) if first else lines[0])]
    # "1. Question? A) x B) y" all on one line
    m = re.search(r"\s\(?[Aa][\.\)]\s*\S.*\s\(?[Bb][\.\)]\s*\S", stem[0])
    rest = list(lines[1:])
    if m and not tags["theory"]:
        stem, rest = [stem[0][:m.start()].strip()], [stem[0][m.start():].strip(), *rest]

    for line in rest:
        if not line.strip():
            continue
        am = _ANSWER.match(line)
        if am:
            answer = clean(am.group(1))
            continue
        if tags["theory"]:          # (a), (b) are parts of it, not options
            if answer:
                answer += "\n" + clean(line)
            else:
                stem.append(clean(line))
            continue
        if _OPTION.match(line):
            for part in _NEXT_OPTION.split(line.strip()):
                om = _OPTION.match(part)
                if om:
                    markers.append(om.group(1).upper())
                    options.append(clean(om.group(2)))
                elif options:
                    options[-1] += " " + clean(part)
            continue
        if options:                 # an option that runs on to the next line
            options[-1] = f"{options[-1]} {clean(line)}".strip()
        else:
            stem.append(clean(line))
    q = build("\n".join(p for p in stem if p), options, answer, markers=markers, **tags)
    q.issues.extend(dict.fromkeys(lost))
    return q


def _which(answer: str, options: list[str], markers: list[str]) -> list[int]:
    """The options an answer names: by its words first, then by letters."""
    said = answer.strip().lower()
    whole = [i for i, o in enumerate(options) if o.strip().lower() == said]
    if whole:
        return whole[:1]
    at = {m: i for i, m in enumerate(markers)}
    if _LETTERS.match(answer.strip()):
        found = [at.get(x.upper()) for x in re.findall(r"[A-H1-8]", re.sub(r"\band\b", " ", answer, flags=re.I), re.I)]
        return list(dict.fromkeys(i for i in found if i is not None))
    m = _LETTER_THEN_TEXT.match(answer.strip())          # "B. Mercury"
    if m and m.group(1).upper() in at:
        return [at[m.group(1).upper()]]
    parts = [p.strip().lower() for p in re.split(r"[;,/]", answer) if p.strip()]
    hits = [next((i for i, o in enumerate(options) if o.strip().lower() == p), None) for p in parts]
    return list(dict.fromkeys(i for i in hits if i is not None)) if None not in hits else []


def build(text: str, options: list[str], answer: str, *, markers: list[str] | None = None,
          difficulty: str = "medium", topic: str = "", marks: float = 1.0,
          theory: bool = False) -> ParsedQuestion:
    """One question from its parts, saying what is wrong with it."""
    issues: list[str] = []
    markers = markers or [chr(65 + i) for i in range(len(options))]
    opts = [{"id": chr(97 + i), "text": o} for i, o in enumerate(options)]
    picked = _which(answer, options, markers) if answer else []
    low = [o.strip().lower() for o in options]
    correct: object
    if theory:                      # the answer, if any, is the marking guide
        kind, opts, correct = "theory", [], answer.strip()[:5000]
    elif not options and answer.strip().lower() in ("true", "false"):
        kind, opts, correct = "boolean", [], answer.strip().lower() == "true"
    elif len(options) == 2 and set(low) == {"true", "false"}:
        kind, opts = "boolean", []
        correct = low[picked[0]] == "true" if len(picked) == 1 else None
        if correct is None:
            issues.append("Choose True or False")
    elif not options:
        kind = "short"
        correct = [p.strip() for p in re.split(r"\s+/\s+|;", answer) if p.strip()]
        if not correct:
            issues.append("No answer was found")
    else:
        ids = [opts[i]["id"] for i in picked]
        kind, correct = ("multiple", ids) if len(ids) > 1 else ("single", ids[0] if ids else None)
        if len(options) < 2:
            issues.append("Needs at least two options")
        if not ids:
            issues.append("Choose the correct answer")
    if not text.strip():
        issues.append("The question has no words")
    if not 0 < marks <= 100:
        issues.append("Marks must be from 1 to 100")
        marks = 1.0
    return ParsedQuestion(text=text.strip(), type=kind, options=opts, correct=correct,
                          difficulty=difficulty, topic=topic[:120], marks=marks, issues=issues)


# ------------------------------------------------------------- spreadsheets
COLUMNS = {
    "question": ("question", "questions", "question text"),
    "answer": ("answer", "correct answer", "correct", "key", "correct option", "ans"),
    "difficulty": ("difficulty", "level"),
    "topic": ("topic",),
    "marks": ("marks", "mark", "score", "points"),
    "type": ("type", "kind", "question type"),
    **{x: (x, f"option {x}", f"option{x}", str(ord(x) - 96)) for x in "abcdef"},
}


def _table(rows: list[list[str]]) -> list[ParsedQuestion] | None:
    """Questions from rows under headings, or None when there are no headings."""
    for n, row in enumerate(rows[:10]):
        head = [" ".join(c.lower().replace("_", " ").replace("*", "").split()) for c in row]
        at = {k: next((i for i, h in enumerate(head) if h in names), None)
              for k, names in COLUMNS.items()}
        if at["question"] is not None and at["answer"] is not None:
            break
    else:
        return None
    out = []
    for row in rows[n + 1:]:
        def cell(key: str) -> str:
            i = at[key]
            return row[i].strip() if i is not None and i < len(row) else ""
        if not cell("question") and not any(cell(x) for x in "abcdef"):
            continue
        options = [cell(x) for x in "abcdef"]
        while options and not options[-1]:
            options.pop()
        level = cell("difficulty").lower()
        issues = []
        try:
            marks = float(cell("marks") or 1)
        except ValueError:
            marks = 1.0
            issues.append(f"“{cell('marks')[:20]}” is not a number of marks, so 1 was used")
        q = build(cell("question"), options, cell("answer"), topic=cell("topic"), marks=marks,
                  difficulty=level if level in ("easy", "medium", "hard") else "medium",
                  theory=cell("type").lower() in ("theory", "essay"))
        if level and level not in ("easy", "medium", "hard"):
            issues.append(f"“{level[:20]}” is not easy, medium or hard, so medium was used")
        if any(not o for o in options):
            q.issues.append("An option is empty")
        # these two are put right already: worth reading, not a reason to stop
        q.notes = issues
        out.append(q)
    return out


def _said(v) -> str:
    """A cell as the teacher sees it: 4 and not 4.0, True and not 1."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _xlsx_rows(data: bytes) -> list[list[str]]:
    from openpyxl import load_workbook
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = [[_said(v) for v in row]
                for row in book.worksheets[0].iter_rows(max_row=1000, max_col=30, values_only=True)]
        book.close()
    except Exception as e:      # openpyxl raises many kinds for a broken file
        raise ValueError("That Excel file could not be opened. Save it again as .xlsx.") from e
    return rows


def _csv_rows(text: str, tabs: bool = False) -> list[list[str]]:
    lines = csv.reader(io.StringIO(text), delimiter="\t" if tabs else (
        ";" if text.split("\n", 1)[0].count(";") > text.split("\n", 1)[0].count(",") else ","))
    try:
        return [row for _, row in zip(range(1000), lines)]
    except csv.Error as e:
        raise ValueError("That CSV file could not be read.") from e


NO_HEADINGS = ("The first row must have the headings Question, A, B, C, D and Answer. "
               "Download the template to see how it should look.")


def template_xlsx() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    book = Workbook()
    sheet = book.active
    sheet.title = "Questions"
    head = ["Question", "A", "B", "C", "D", "E", "Answer", "Difficulty", "Topic", "Marks", "Type"]
    sheet.append(head)
    for row in (
        ["What is 15% of 200?", "20", "30", "35", "45", "", "B", "easy", "Percentages", 1],
        ["Which of these are mammals?", "Goat", "Lizard", "Whale", "Tilapia", "", "A, C", "medium", "Animals", 2],
        ["The sun is a star.", "", "", "", "", "", "True", "easy", "The solar system", 1],
        ["Name the gas that plants take in to make food.", "", "", "", "", "",
         "carbon dioxide ; CO2", "medium", "Photosynthesis", 1],
        ["Simplify x^{2} × x^{3}", "x^{5}", "x^{6}", "2x^{5}", "x", "", "A", "hard", "Indices", 1],
        ["Explain two ways to prevent malaria.", "", "", "", "", "",
         "2 marks for each way, 1 mark for each reason", "medium", "Health", 6, "theory"],
    ):
        sheet.append(row)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0B1F3A")
    for col, wide in zip("ABCDEFGHIJK", (52, 16, 16, 16, 16, 16, 20, 12, 20, 8, 10)):
        sheet.column_dimensions[col].width = wide
    for row in sheet.iter_rows(min_row=2, max_row=7):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "A2"
    levels = DataValidation(type="list", formula1='"easy,medium,hard"', allow_blank=True)
    sheet.add_data_validation(levels)
    levels.add("H2:H1000")
    kinds = DataValidation(type="list", formula1='"theory"', allow_blank=True)
    sheet.add_data_validation(kinds)
    kinds.add("K2:K1000")
    notes = book.create_sheet("How to fill it")
    for line in (
        "Write one question in each row. Delete the six examples first.",
        "Answer: the letter of the right option, for example B.",
        "More than one right option: write the letters with commas, for example A, C.",
        "True or false: leave the options empty and write True or False as the answer.",
        "Short answer: leave the options empty. Put ; between answers you accept.",
        "Theory: write theory under Type, and your marking guide under Answer. Students never see it.",
        "Powers and small numbers: x^{2} shows x with a small 2 above, H_{2}O a small 2 below.",
        "Fractions: {3/4}. Roots: √{x + 1}.",
        "Pictures are added in Fiyox, after you upload this file.",
    ):
        notes.append([line])
    notes.column_dimensions["A"].width = 95
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# ------------------------------------------------------------------- the doors
def parse_text(text: str) -> list[ParsedQuestion]:
    """Pasted text: numbered questions, or cells copied from a spreadsheet."""
    first = next((x for x in text.splitlines() if x.strip()), "")
    if "\t" in first:
        table = _table(_csv_rows(text.strip("\n"), tabs=True))
        if table is not None:
            return table
    return parse_questions(text)


def parse_document(filename: str, data: bytes) -> list[ParsedQuestion]:
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("File is too large (max 5 MB).")
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".csv")):
        if name.endswith(".xlsx"):
            rows = _xlsx_rows(data)
        else:
            try:
                rows = _csv_rows(data.decode("utf-8-sig"))
            except UnicodeDecodeError:          # saved by an older Excel
                rows = _csv_rows(data.decode("cp1252", errors="replace"))
        table = _table(rows)
        if table is None:
            raise ValueError(NO_HEADINGS)
        return table
    if name.endswith(".docx"):
        return parse_questions(_docx_text(data))
    if name.endswith(".pdf"):
        return parse_questions(_pdf_text(data))
    if name.endswith((".doc", ".xls")):
        raise ValueError("That is an old Office file. Open it, save it as .docx or .xlsx, "
                         "and upload it again.")
    raise ValueError("Upload an Excel (.xlsx), CSV, Word (.docx) or PDF file.")
