#!/usr/bin/env python3
"""
Generates fictional demo data for JARVIS: markdown notes, text files, PDFs,
a fake inbox, and a small task list. No real personal information.

Deterministic: same seed, same file set, same graph structure every run.
Due dates are expressed as offsets from "today" so the demo stays useful
over time, but the set of nodes/edges never changes between runs.
"""

from __future__ import annotations

import datetime
import json
import random
import shutil
import zlib
from pathlib import Path

SEED = 42
DEMO_DIR = Path(__file__).resolve().parent / "demo"
TODAY = datetime.date.today()


def offset_date(days: int) -> str:
    return (TODAY + datetime.timedelta(days=days)).isoformat()


def frontmatter(**kwargs) -> str:
    lines = ["---"]
    for k, v in kwargs.items():
        if v is not None:
            lines.append(f"{k}: {v}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


NOTES: dict[str, dict] = {
    "Athlete-Branding.md": {
        "title": "Athlete Branding",
        "importance": "high",
        "body": """# Athlete Branding

Core framework for building an athlete's personal brand: story, platform,
partnerships, and content cadence.

Related work: [[Marketing Strategy]], [[Project Timeline]], [[Marcus Reed Profile]],
[[Titan Sports Agency]], [[Apex Footwear Campaign]], [[Career Goals]],
[[Content Calendar]], [[Client Outreach Notes]].

## Pillars
- Authentic story first, sponsorship second.
- Consistent visual identity across platforms.
- Community before campaign.

See [[Sports Marketing Class]] for the underlying theory.
""",
    },
    "Marketing-Strategy.md": {
        "title": "Marketing Strategy",
        "due": offset_date(1),
        "importance": "high",
        "body": """# Marketing Strategy

Class project for [[Sports Marketing Class]]. Strategy deck covering
positioning, channels, and budget for the [[Apex Footwear Campaign]].

Links: [[Athlete Branding]], [[Project Timeline]], [[Titan Sports Agency]].

## Status
Draft complete. Needs final numbers from [[Client Outreach Notes]] before submission.
""",
    },
    "Project-Timeline.md": {
        "title": "Project Timeline",
        "importance": "medium",
        "body": """# Project Timeline

Milestones for [[Apex Footwear Campaign]] and [[Marketing Strategy]].

- Kickoff: complete
- Draft strategy: complete
- Client review: pending
- Launch: see [[Content Calendar]]

Related: [[Athlete Branding]], [[Titan Sports Agency]].
""",
    },
    "Titan-Sports-Agency.md": {
        "title": "Titan Sports Agency",
        "importance": "high",
        "body": """# Titan Sports Agency

Fictional agency client. Contact: Dana Whitfield, Partnerships Lead.

Working with them on [[Apex Footwear Campaign]] and representing
[[Marcus Reed Profile]]. Reference [[Client Outreach Notes]] for the last
call summary.

See also [[Athlete Branding]], [[Marketing Strategy]].
""",
    },
    "Apex-Footwear-Campaign.md": {
        "title": "Apex Footwear Campaign",
        "due": offset_date(4),
        "importance": "high",
        "body": """# Apex Footwear Campaign

Fictional footwear brand campaign for [[Marcus Reed Profile]], run through
[[Titan Sports Agency]].

Deliverables tracked in [[Project Timeline]] and [[Content Calendar]].
Strategy doc: [[Marketing Strategy]].
""",
    },
    "Marcus-Reed-Profile.md": {
        "title": "Marcus Reed Profile",
        "importance": "medium",
        "body": """# Marcus Reed Profile

Fictional client athlete. Track, Morehouse-adjacent alumni network intro
via [[Networking Contacts]].

Campaigns: [[Apex Footwear Campaign]]. Agency: [[Titan Sports Agency]].
Brand pillars: [[Athlete Branding]].
""",
    },
    "Brand-Strategy-201.md": {
        "title": "Brand Strategy 201",
        "importance": "medium",
        "body": """# Brand Strategy 201

Coursework notes. Positioning statements, brand architecture, case studies.

Ties into [[Athlete Branding]] and [[Marketing Strategy]].
Reading list: [[Reading List]].
""",
    },
    "Sports-Marketing-Class.md": {
        "title": "Sports Marketing Class",
        "due": offset_date(2),
        "importance": "high",
        "body": """# Sports Marketing Class

Weekly reading response due. Current unit: sponsorship economics.

Project: [[Marketing Strategy]]. See also [[Athlete Branding]].
""",
    },
    "Digital-Media-Class.md": {
        "title": "Digital Media Class",
        "due": offset_date(6),
        "importance": "low",
        "body": """# Digital Media Class

Short-form content assignment. Analyze a campaign's platform mix.

Reference: [[Content Calendar]], [[Athlete Branding]].
""",
    },
    "Internship-Search.md": {
        "title": "Internship Search",
        "due": offset_date(3),
        "importance": "high",
        "body": """# Internship Search

Targeting brand strategy and sports marketing internships for summer.

Materials: [[Resume Draft]], [[LinkedIn Strategy]].
Contacts: [[Networking Contacts]].
Tied to long-term goal: [[Career Goals]].
""",
    },
    "Resume-Draft.md": {
        "title": "Resume Draft",
        "importance": "medium",
        "body": """# Resume Draft

Current draft targeting athlete branding / marketing internships.

Feeds [[Internship Search]]. Keep in sync with [[LinkedIn Strategy]].
""",
    },
    "LinkedIn-Strategy.md": {
        "title": "LinkedIn Strategy",
        "importance": "low",
        "body": """# LinkedIn Strategy

Posting cadence and connection targets for [[Internship Search]].

Ties to [[Career Goals]] and [[Networking Contacts]].
""",
    },
    "Networking-Contacts.md": {
        "title": "Networking Contacts",
        "importance": "medium",
        "body": """# Networking Contacts

Fictional contact list for career development.

- Dana Whitfield — [[Titan Sports Agency]]
- Morehouse alumni network — sports business track

Referenced by [[Internship Search]], [[Marcus Reed Profile]].
""",
    },
    "Gym-Routine.md": {
        "title": "Gym Routine",
        "importance": "medium",
        "body": """# Gym Routine

Recurring. Push/pull/legs, mornings before class.

See [[Weekly Schedule]] for placement.
""",
    },
    "Weekly-Schedule.md": {
        "title": "Weekly Schedule",
        "importance": "low",
        "body": """# Weekly Schedule

Recurring commitments: classes, [[Gym Routine]], agency check-ins with
[[Titan Sports Agency]].
""",
    },
    "Career-Goals.md": {
        "title": "Career Goals",
        "importance": "high",
        "body": """# Career Goals

Long-term goal: become an athlete brand strategist.

Path: [[Internship Search]] → agency or brand-side marketing role →
specialize in [[Athlete Branding]].
""",
    },
    "Client-Outreach-Notes.md": {
        "title": "Client Outreach Notes",
        "importance": "medium",
        "body": """# Client Outreach Notes

Call notes with [[Titan Sports Agency]] re: [[Apex Footwear Campaign]] budget
and timeline. Numbers pending finance sign-off; needed for [[Marketing Strategy]].
""",
    },
    "Content-Calendar.md": {
        "title": "Content Calendar",
        "due": offset_date(9),
        "importance": "medium",
        "body": """# Content Calendar

Posting schedule for [[Apex Footwear Campaign]] launch.

See [[Project Timeline]] and [[Digital Media Class]].
""",
    },
}

TEXT_FILES: dict[str, str] = {
    "quick-notes.txt": (
        "Quick notes\n\n"
        "- Follow up with Titan Sports Agency on contract redline\n"
        "- Ask Professor Smith about extension policy\n"
        "- Print Marketing Strategy deck for review\n"
    ),
    "reading-list.txt": None,  # filled in below with seeded shuffle
    "contacts.txt": (
        "Contacts (fictional demo data)\n\n"
        "Dana Whitfield - Titan Sports Agency - Partnerships Lead\n"
        "Professor Smith - Sports Marketing - Instructor\n"
        "Career Center - Morehouse College - Internship advising\n"
    ),
    "budget.txt": (
        "Personal budget notes\n\n"
        "Monthly gym membership, textbooks, campaign travel (reimbursed by agency).\n"
        "No purchases or subscriptions should ever be started automatically.\n"
    ),
    "meeting-notes-08-01.txt": (
        "Meeting notes\n\n"
        "Attendees: Dana Whitfield (Titan Sports Agency)\n"
        "Topic: Apex Footwear Campaign timeline\n"
        "Outcome: strategy draft due before next call.\n"
    ),
}

READING_ITEMS = [
    "Sponsorship Economics in College Sports - course packet",
    "Brand Architecture Basics - Brand Strategy 201",
    "Case Study: Athlete-Led Product Lines",
    "Personal Branding for NIL Athletes",
    "Digital Media Distribution Models",
]


def build_reading_list() -> str:
    rng = random.Random(SEED)
    items = READING_ITEMS[:]
    rng.shuffle(items)
    lines = ["Reading List\n"]
    for item in items:
        lines.append(f"- {item}")
    return "\n".join(lines) + "\n"


EMAILS = {
    "messages": [
        {
            "provider": "gmail",
            "id": "g1",
            "from": "Titan Sports Agency <partnerships@titansportsagency-demo.example>",
            "subject": "Athlete branding discussion — next steps",
            "snippet": "Following up on the Apex Footwear campaign timeline and budget numbers.",
            "important": True,
        },
        {
            "provider": "gmail",
            "id": "g2",
            "from": "Professor Smith <smith@morehouse-demo.example>",
            "subject": "Assignment update — Sports Marketing",
            "snippet": "Reading response deadline moved up, see syllabus note.",
            "important": True,
        },
        {
            "provider": "gmail",
            "id": "g3",
            "from": "Campus Recreation <recreation@morehouse-demo.example>",
            "subject": "Gym hours this week",
            "snippet": "Updated hours for the fitness center this week only.",
            "important": False,
        },
        {
            "provider": "gmail",
            "id": "g4",
            "from": "Newsletter <news@sportsbiz-demo.example>",
            "subject": "This week in sports business",
            "snippet": "Weekly roundup of sports marketing news.",
            "important": False,
        },
        {
            "provider": "outlook",
            "id": "o1",
            "from": "Career Center <careers@morehouse-demo.example>",
            "subject": "Internship contact — interview request",
            "snippet": "A recruiter would like to schedule a call about a marketing internship.",
            "important": True,
        },
        {
            "provider": "outlook",
            "id": "o2",
            "from": "Dana Whitfield <dana.whitfield@titansportsagency-demo.example>",
            "subject": "Contract redline attached",
            "snippet": "Please review the redlined agency agreement before Friday.",
            "important": True,
        },
        {
            "provider": "outlook",
            "id": "o3",
            "from": "Bookstore <orders@campusbooks-demo.example>",
            "subject": "Your order has shipped",
            "snippet": "Textbook order confirmation.",
            "important": False,
        },
    ]
}

TASKS = {
    "tasks": [
        {"title": "Submit Sports Marketing reading response", "due": offset_date(2), "importance": "high"},
        {"title": "Reply to internship interview request", "due": offset_date(1), "importance": "high"},
        {"title": "Review Titan Sports Agency contract redline", "due": offset_date(3), "importance": "high"},
        {"title": "Gym — push day", "due": offset_date(0), "importance": "medium"},
        {"title": "Update LinkedIn with Apex Footwear campaign work", "due": offset_date(10), "importance": "low"},
        {"title": "Laundry / weekly reset", "due": offset_date(2), "importance": "low"},
    ]
}


# ---------------------------------------------------------------------------
# Minimal PDF writer (stdlib only) so the demo can exercise PDF indexing.
# ---------------------------------------------------------------------------

def _pdf_escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def write_simple_pdf(path: Path, lines: list[str]) -> None:
    content_lines = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
    for i, line in enumerate(lines):
        if i == 0:
            content_lines.append(f"({_pdf_escape(line)}) Tj")
        else:
            content_lines.append("T*")
            content_lines.append(f"({_pdf_escape(line)}) Tj")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin-1")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
        b"/MediaBox [0 0 612 792] /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    _write_pdf(path, objects)


def write_unparseable_pdf(path: Path, lines: list[str]) -> None:
    """A PDF whose content stream is FlateDecode-compressed. Our
    stdlib-only extractor deliberately refuses these rather than guess."""
    content_lines = ["BT", "/F1 12 Tf", "72 720 Td"]
    for line in lines:
        content_lines.append(f"({_pdf_escape(line)}) Tj")
    content_lines.append("ET")
    raw_stream = "\n".join(content_lines).encode("latin-1")
    compressed = zlib.compress(raw_stream)

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
        b"/MediaBox [0 0 612 792] /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(compressed) + compressed + b"\nendstream",
    ]
    _write_pdf(path, objects)


def _write_pdf(path: Path, objects: list[bytes]) -> None:
    buf = bytearray()
    buf += b"%PDF-1.4\n"
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf += f"{i} 0 obj\n".encode("latin-1")
        buf += obj
        buf += b"\nendobj\n"
    xref_offset = len(buf)
    n = len(objects) + 1
    buf += f"xref\n0 {n}\n".encode("latin-1")
    buf += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        buf += f"{off:010d} 00000 n \n".encode("latin-1")
    buf += f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF".encode("latin-1")
    path.write_bytes(bytes(buf))


def main() -> None:
    random.seed(SEED)

    if DEMO_DIR.exists():
        shutil.rmtree(DEMO_DIR)
    DEMO_DIR.mkdir(parents=True)

    for filename, note in NOTES.items():
        fm = frontmatter(title=note["title"], due=note.get("due"), importance=note.get("importance"))
        (DEMO_DIR / filename).write_text(fm + note["body"], encoding="utf-8")

    TEXT_FILES["reading-list.txt"] = build_reading_list()
    for filename, text in TEXT_FILES.items():
        (DEMO_DIR / filename).write_text(text, encoding="utf-8")

    write_simple_pdf(
        DEMO_DIR / "syllabus-brand-strategy.pdf",
        ["Brand Strategy 201 - Syllabus", "Instructor: Professor Smith",
         "Unit 3: Athlete Branding and NIL", "Reading response due weekly."],
    )
    write_simple_pdf(
        DEMO_DIR / "client-contract-summary.pdf",
        ["Titan Sports Agency - Contract Summary", "Client: Apex Footwear Campaign",
         "Term: one campaign cycle", "See Client Outreach Notes for call details."],
    )
    write_unparseable_pdf(
        DEMO_DIR / "scanned-handout.pdf",
        ["This text is compressed and intentionally not extracted."],
    )

    (DEMO_DIR / "emails.json").write_text(json.dumps(EMAILS, indent=2), encoding="utf-8")
    (DEMO_DIR / "tasks.json").write_text(json.dumps(TASKS, indent=2), encoding="utf-8")

    md = sum(1 for f in DEMO_DIR.iterdir() if f.suffix == ".md")
    txt = sum(1 for f in DEMO_DIR.iterdir() if f.suffix == ".txt")
    pdf = sum(1 for f in DEMO_DIR.iterdir() if f.suffix == ".pdf")
    print(f"Demo data generated in {DEMO_DIR}")
    print(f"Markdown: {md}  Text: {txt}  PDF: {pdf}")


if __name__ == "__main__":
    main()
