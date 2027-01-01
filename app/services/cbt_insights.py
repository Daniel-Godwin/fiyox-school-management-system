"""What a finished test says about the class: how the scores are spread, and
which questions and topics most students missed."""
from collections import Counter

from app.models.cbt import Q_BOOLEAN, Q_MULTIPLE, Q_SHORT, Q_SINGLE, Q_THEORY, CBTAttempt
from app.services.cbt import _norm

FEW = 5         # fewer papers than this say little about a question


def spread(scores: list[tuple[float, str]], pass_mark: float) -> dict | None:
    """Scores in per cent with the student's name, in ten steps of ten."""
    if not scores:
        return None
    bands: list[list[str]] = [[] for _ in range(10)]
    for p, name in scores:
        bands[min(9, max(0, int(p // 10)))].append(name)
    only = sorted(p for p, _ in scores)
    mid = len(only) // 2
    passed = sum(p >= pass_mark for p in only)
    return {
        "students": len(only), "average": round(sum(only) / len(only), 1),
        "middle": round(only[mid] if len(only) % 2 else (only[mid - 1] + only[mid]) / 2, 1),
        "highest": round(only[-1], 1), "lowest": round(only[0], 1),
        "passed": passed, "pass_rate": round(passed / len(only) * 100),
        "bands": [{"from": i * 10, "to": 100 if i == 9 else i * 10 + 9,
                   "students": sorted(names)} for i, names in enumerate(bands)],
    }


def _picked(q, said) -> list[str]:
    if said in (None, "", []):
        return []
    if q.type == Q_BOOLEAN:
        return ["true" if str(said).lower() == "true" else "false"]
    return [str(x) for x in (said if isinstance(said, (list, tuple)) else [said])]


def by_question(papers: list[tuple[CBTAttempt, list]], topics: dict[str, str]) -> list[dict]:
    """Each question over every paper that carried it, hardest first."""
    seen: dict[str, dict] = {}
    for a, questions in papers:
        for q in questions:
            m = (a.breakdown or {}).get(q.id)
            if m is None or m.get("pending") or m.get("skipped"):
                continue
            x = seen.setdefault(q.id, {"q": q, "asked": 0, "right": 0, "empty": 0,
                                       "share": 0.0, "said": Counter()})
            said = (a.answers or {}).get(q.id)
            x["asked"] += 1
            x["right"] += bool(m.get("correct"))
            x["share"] += m.get("marks", 0) / (m.get("max") or 1)
            if said in (None, "", []) or not str(said).strip():
                x["empty"] += 1
            elif q.type == Q_SHORT:
                if not m.get("correct"):
                    x["said"][_norm(said)[:80]] += 1
            elif q.type != Q_THEORY:
                x["said"].update(_picked(q, said))
    out = []
    for qid, x in seen.items():
        q, n = x["q"], x["asked"]
        key = {str(k) for k in _picked(q, q.correct)} if q.type in (Q_SINGLE, Q_MULTIPLE, Q_BOOLEAN) else set()
        options = ([{"id": "true", "text": "True"}, {"id": "false", "text": "False"}]
                   if q.type == Q_BOOLEAN else q.options or [])
        choices = [{"text": o.get("text"), "count": x["said"][str(o.get("id"))],
                    "right": str(o.get("id")) in key} for o in options]
        wrong = max((c["count"] for c in choices if not c["right"]), default=0)
        answered = n - x["empty"]
        out.append({
            "id": qid, "text": q.text, "type": q.type, "image_id": q.image_id, "marks": q.marks,
            "topic": topics.get(qid, ""), "asked": n, "right": x["right"], "empty": x["empty"],
            "percent": round(x["share"] / n * 100), "choices": choices,
            "wrong_answers": [{"text": t, "count": c} for t, c in x["said"].most_common(3)]
            if q.type == Q_SHORT else [],
            # most of the class agreed on a "wrong" option: the key may be the wrong one
            "check_key": (q.type in (Q_SINGLE, Q_BOOLEAN) and answered >= FEW
                          and wrong > x["right"] and wrong >= answered / 2),
        })
    return sorted(out, key=lambda r: (r["percent"], -r["asked"]))


def by_topic(rows: list[dict]) -> list[dict]:
    """How much of the marks the class got in each topic, weakest first."""
    got: dict[str, list[float]] = {}
    for r in rows:
        if r["topic"]:
            t = got.setdefault(r["topic"], [0, 0, 0])
            weight = r["asked"] * r["marks"]
            t[0] += r["percent"] * weight
            t[1] += weight
            t[2] += 1
    return sorted(({"topic": k, "percent": round(a / w), "questions": n}
                   for k, (a, w, n) in got.items()), key=lambda x: x["percent"])
