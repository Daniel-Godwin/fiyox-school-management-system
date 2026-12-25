"""Score-column headings on the report card must stay inside their own column."""
import pytest
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.services.report_pdf import _HEAD_FONT, _HEAD_PAD, _SCORE_COL, _score_columns

SLACK = 18 * mm


@pytest.mark.parametrize("names", [
    ["Test 1", "Test 2", "Assignment", "Exam"],
    ["First Continuous Assessment", "Second Continuous Assessment", "Examination"],
    ["Assignment", "Practical", "Presentation", "Attendance", "Examination"],
    ["Psychomotordevelopmentassessment", "Exam"],
])
def test_headings_fit_their_columns(names):
    cols = _score_columns([{"name": n, "max": 10} for n in names], SLACK)
    for text, width, size in cols:
        for line in text.split("\n"):
            assert stringWidth(line, _HEAD_FONT, size) <= width - 2 * _HEAD_PAD + 0.01, (line, width)
    assert sum(w for _, w, _ in cols) <= _SCORE_COL * len(names) + SLACK + 0.01


def test_short_headings_keep_the_standard_width_and_size():
    cols = _score_columns([{"name": "Test 1", "max": 10}, {"name": "Exam", "max": 70}], SLACK)
    assert [(t, w, s) for t, w, s in cols] == [
        ("Test 1\n/10", _SCORE_COL, 7.5), ("Exam\n/70", _SCORE_COL, 7.5)]


def test_no_score_columns():
    assert _score_columns([], SLACK) == []
