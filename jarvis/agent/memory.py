"""
Long-term memory: one Markdown file per remembered fact, stored only in
jarvis/memory/. This is the only location in the whole application that
JARVIS ever writes to.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

MEMORY_DIR = Path(__file__).resolve().parent.parent / "memory"

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(text: str) -> str:
    slug = _SLUG_RE.sub("-", text.lower()).strip("-")
    return slug[:60] or "note"


def remember(fact: str, summary: str | None = None) -> dict:
    """Write one fact to memory/. Returns the file that was written."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()
    slug = _slugify(summary or fact)
    filename = f"{today}-{slug}.md"
    path = MEMORY_DIR / filename

    n = 2
    while path.exists():
        path = MEMORY_DIR / f"{today}-{slug}-{n}.md"
        n += 1

    body = f"# {summary or fact}\n\nDate: {today}\n\n{fact}\n"
    path.write_text(body, encoding="utf-8")
    return {"filename": path.name, "fact": fact}


def list_memories() -> list[dict]:
    if not MEMORY_DIR.exists():
        return []
    out = []
    for path in sorted(MEMORY_DIR.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        out.append({"filename": path.name, "content": text})
    return out


def search_memories(query: str) -> list[dict]:
    query_lower = query.lower()
    return [m for m in list_memories() if query_lower in m["content"].lower()]
