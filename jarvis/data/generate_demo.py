#!/usr/bin/env python3
"""
Builds the demo vault: fixtures shaped like Zane's actual life (classes,
assignments, lecture notes, budget, inbox, calendar) so the app is safe to
screen-record. Fixed random seed -> identical output every run.

Usage: python3 generate_demo.py
"""
from __future__ import annotations

import json
import random
import zlib
from pathlib import Path

SEED = 42
HERE = Path(__file__).resolve().parent
DEMO = HERE / "demo"
VAULT = DEMO / "vault"

CLASSES = [
    ("Intro to Machine Learning", "CS 4780", "MWF 10:00", "Prof. Okafor"),
    ("Organic Chemistry II", "CHEM 2020", "TuTh 1:00", "Prof. Reyes"),
    ("American Literature 1900-Present", "ENGL 3110", "MW 2:30", "Prof. Lindqvist"),
    ("Microeconomics", "ECON 1010", "TuTh 9:30", "Prof. Bass"),
]

ASSIGNMENTS = [
    # title, class, due, weight, status
    ("ML Problem Set 3 - Gradient Descent", "Intro to Machine Learning", "2025-09-12", 8, "in progress"),
    ("ML Midterm", "Intro to Machine Learning", "2025-10-06", 25, "not started"),
    ("OChem Lab Report - Esterification", "Organic Chemistry II", "2025-09-10", 12, "in progress"),
    ("OChem Problem Set 4", "Organic Chemistry II", "2025-09-15", 6, "not started"),
    ("Lit Essay - Modernist Voice", "American Literature 1900-Present", "2025-09-09", 15, "submitted"),
    ("Lit Reading Response 5", "American Literature 1900-Present", "2025-09-11", 3, "not started"),
    ("Econ Problem Set 3", "Microeconomics", "2025-09-13", 7, "not started"),
    ("Econ Group Project Proposal", "Microeconomics", "2025-09-17", 10, "not started"),
    ("ML Problem Set 2 - Linear Regression", "Intro to Machine Learning", "2025-08-29", 8, "graded"),
    ("OChem Quiz 2", "Organic Chemistry II", "2025-09-05", 4, "graded"),
]

NOTES = [
    ("Backprop Walkthrough", "Intro to Machine Learning",
     "Chain rule applied layer by layer. See [[ML Problem Set 3 - Gradient Descent]] "
     "for the derivative I keep messing up. Cross-reference [[Loss Functions Cheat Sheet]]."),
    ("Loss Functions Cheat Sheet", "Intro to Machine Learning",
     "MSE vs cross-entropy, when to use which. Ties into [[Intro to Machine Learning]] midterm scope."),
    ("SN1 vs SN2 Mechanisms", "Organic Chemistry II",
     "Rate-determining step differences. Needed for [[OChem Problem Set 4]] and the "
     "[[OChem Lab Report - Esterification]] discussion section."),
    ("Esterification Mechanism Sketch", "Organic Chemistry II",
     "Fischer esterification steps, protonation order. Directly feeds "
     "[[OChem Lab Report - Esterification]]."),
    ("Modernism vs Postmodernism", "American Literature 1900-Present",
     "Fragmentation, unreliable narration. Core to [[Lit Essay - Modernist Voice]]."),
    ("Faulkner Reading Notes", "American Literature 1900-Present",
     "Stream of consciousness examples. Related to [[Modernism vs Postmodernism]]."),
    ("Elasticity Formulas", "Microeconomics",
     "Price elasticity of demand, cross-price elasticity. Needed for [[Econ Problem Set 3]]."),
    ("Market Structures Comparison", "Microeconomics",
     "Perfect competition vs monopoly vs oligopoly. Background for "
     "[[Econ Group Project Proposal]]."),
    ("Study Group Schedule", None,
     "Weekly sync times: [[Intro to Machine Learning]] group Sundays 6pm, "
     "[[Organic Chemistry II]] lab partners Tuesdays after class."),
    ("Semester Goals", None,
     "Keep [[Microeconomics]] and [[Intro to Machine Learning]] above a B+. "
     "Don't let [[Organic Chemistry II]] labs pile up."),
]

INBOX = [
    {"from": "prof.okafor@university.edu", "subject": "ML Midterm room change", "date": "2025-09-02",
     "snippet": "Midterm moves to Baker Hall 200, same time.", "read": False,
     "matches_note": "ML Midterm"},
    {"from": "reyes.lab@university.edu", "subject": "Esterification lab safety reminder", "date": "2025-09-04",
     "snippet": "Goggles mandatory, report due the following Wednesday.", "read": False,
     "matches_note": "OChem Lab Report - Esterification"},
    {"from": "econ-club@university.edu", "subject": "Group project sign-up closes Friday", "date": "2025-09-05",
     "snippet": "Sign up for the Econ 1010 project groups before Friday 5pm.", "read": False,
     "matches_note": "Econ Group Project Proposal"},
    {"from": "registrar@university.edu", "subject": "Add/drop deadline reminder", "date": "2025-09-01",
     "snippet": "Last day to drop a class without a W is September 8.", "read": True,
     "matches_note": None},
    {"from": "campus-jobs@university.edu", "subject": "Work-study hours due", "date": "2025-09-03",
     "snippet": "Submit last week's work-study hours by Friday.", "read": False,
     "matches_note": None},
]

CALENDAR = [
    {"title": "Intro to Machine Learning", "date": "2025-09-08", "start": "10:00", "end": "10:50"},
    {"title": "Microeconomics", "date": "2025-09-08", "start": "09:30", "end": "10:45"},
    {"title": "American Literature 1900-Present", "date": "2025-09-08", "start": "14:30", "end": "15:45"},
    {"title": "OChem Lab", "date": "2025-09-08", "start": "16:00", "end": "18:00"},
    {"title": "ML Study Group", "date": "2025-09-07", "start": "18:00", "end": "19:30"},
]


def slug(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def write_pdf_demo():
    """A tiny hand-built, flate-compressed PDF so vault.py's PDF path gets
    exercised by the demo without needing a PDF-writing dependency."""
    text = "Syllabus excerpt: late work loses 10 percent per day. Office hours Thursdays 2 to 4."
    stream = f"BT /F1 12 Tf 72 712 Td ({text}) Tj ET".encode("latin-1")
    compressed = zlib.compress(stream)

    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(
        b"<< /Length " + str(len(compressed)).encode() + b" /Filter /FlateDecode >>\nstream\n"
        + compressed + b"\nendstream"
    )

    out = [b"%PDF-1.4\n"]
    offsets = [0]
    for i, body in enumerate(objects, start=1):
        offsets.append(sum(len(p) for p in out))
        out.append(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref_offset = sum(len(p) for p in out)
    out.append(f"xref\n0 {len(objects) + 1}\n".encode())
    out.append(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.append(f"{off:010d} 00000 n \n".encode())
    out.append(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF".encode()
    )
    (VAULT / "Classes" / "Syllabus Excerpt.pdf").write_bytes(b"".join(out))


def main():
    random.seed(SEED)
    for folder in ("Classes", "Assignments", "Notes", "Budget"):
        (VAULT / folder).mkdir(parents=True, exist_ok=True)

    for name, code, meeting, prof in CLASSES:
        related_assignments = [a[0] for a in ASSIGNMENTS if a[1] == name]
        related_notes = [n[0] for n in NOTES if n[1] == name]
        body = [
            f"# {name}\n",
            f"Code: {code}",
            f"Meets: {meeting}",
            f"Instructor: {prof}\n",
            "## Assignments",
        ]
        body += [f"- [[{a}]]" for a in related_assignments] or ["- (none yet)"]
        body.append("\n## Notes")
        body += [f"- [[{n}]]" for n in related_notes] or ["- (none yet)"]
        (VAULT / "Classes" / f"{name}.md").write_text("\n".join(body) + "\n", encoding="utf-8")

    for title, cls, due, weight, status in ASSIGNMENTS:
        body = [
            f"# {title}\n",
            f"Class: [[{cls}]]",
            f"Due: {due}",
            f"Weight: {weight}%",
            f"Status: {status}",
        ]
        (VAULT / "Assignments" / f"{title}.md").write_text("\n".join(body) + "\n", encoding="utf-8")

    for title, cls, body_text in NOTES:
        header = f"# {title}\n\n"
        if cls:
            header += f"Class: [[{cls}]]\n\n"
        (VAULT / "Notes" / f"{title}.md").write_text(header + body_text + "\n", encoding="utf-8")

    tuition_buffer = random.choice([180, 220, 260])
    budget_body = f"""# Budget Overview

Monthly allowance: $650
Rent share: $410
Groceries: $140
Textbooks (one-time, this month): $95
Buffer remaining: ${tuition_buffer}

Notes: Buffer is what's left after fixed costs; it is not free spending
money until textbooks for the semester are fully paid.
"""
    (VAULT / "Budget" / "Budget Overview.md").write_text(budget_body, encoding="utf-8")

    write_pdf_demo()

    (DEMO / "inbox.json").write_text(json.dumps(INBOX, indent=2), encoding="utf-8")
    (DEMO / "calendar.json").write_text(json.dumps(CALENDAR, indent=2), encoding="utf-8")
    (DEMO / "budget.json").write_text(
        json.dumps({
            "allowance": 650, "rent": 410, "groceries": 140,
            "textbooks_one_time": 95, "buffer_remaining": tuition_buffer,
        }, indent=2),
        encoding="utf-8",
    )

    note_count = len(CLASSES) + len(ASSIGNMENTS) + len(NOTES) + 1 + 1  # +budget +pdf
    print(f"Wrote {note_count} vault files to {VAULT}")
    print(f"Wrote inbox.json ({len(INBOX)}), calendar.json ({len(CALENDAR)}), budget.json to {DEMO}")


if __name__ == "__main__":
    main()
