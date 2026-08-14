"""
Writes to memory/ and nowhere else. One dated markdown file per fact.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parent
MEMORY_DIR = AGENT_DIR.parent / "memory"


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "note"


def remember(fact: str) -> Path:
    """Writes one fact to one new dated file. Returns the path written.
    Caller (tools.py) is responsible for telling Zane what was written."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y-%m-%d")
    filename = f"{stamp}-{_slug(fact)}.md"
    path = MEMORY_DIR / filename
    n = 2
    while path.exists():
        path = MEMORY_DIR / f"{stamp}-{_slug(fact)}-{n}.md"
        n += 1
    path.write_text(
        f"# Remembered {now.strftime('%Y-%m-%d %H:%M UTC')}\n\n{fact.strip()}\n",
        encoding="utf-8",
    )
    return path


def recent(limit: int = 20) -> list[dict]:
    if not MEMORY_DIR.exists():
        return []
    files = sorted(MEMORY_DIR.glob("*.md"), reverse=True)[:limit]
    out = []
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        body = text.split("\n\n", 1)[1].strip() if "\n\n" in text else text.strip()
        out.append({"file": f.name, "fact": body})
    return out
