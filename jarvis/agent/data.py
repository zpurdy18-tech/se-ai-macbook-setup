"""
The only file that touches Zane's real data.

Every other module asks *this* file where to look, never the filesystem or
os.environ directly. That keeps the demo/real switch in exactly one place.

JARVIS_DEMO defaults to "1" — you have to opt IN to your real life.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parent
JARVIS_DIR = AGENT_DIR.parent
DEMO_DIR = JARVIS_DIR / "data" / "demo"

SKIP_DIR_NAMES = {"node_modules", ".git", "__pycache__", ".obsidian"}
MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MB
INDEXABLE_SUFFIXES = {".md", ".markdown", ".txt", ".pdf"}


def is_demo() -> bool:
    return os.environ.get("JARVIS_DEMO", "1") != "0"


def vault_folders() -> list[Path]:
    """Folders to index, read-only, recursively."""
    if is_demo():
        return [DEMO_DIR / "vault"]
    raw = os.environ.get("JARVIS_VAULT_PATHS", "")
    paths = [Path(p.strip()).expanduser() for p in raw.split(",") if p.strip()]
    return [p for p in paths if p.exists() and p.is_dir()]


def inbox_path() -> Path | None:
    if is_demo():
        return DEMO_DIR / "inbox.json"
    raw = os.environ.get("JARVIS_INBOX_PATH", "").strip()
    return Path(raw).expanduser() if raw else None


def calendar_path() -> Path | None:
    if is_demo():
        return DEMO_DIR / "calendar.json"
    raw = os.environ.get("JARVIS_CALENDAR_PATH", "").strip()
    return Path(raw).expanduser() if raw else None


def budget_path() -> Path | None:
    if is_demo():
        return DEMO_DIR / "budget.json"
    raw = os.environ.get("JARVIS_BUDGET_PATH", "").strip()
    return Path(raw).expanduser() if raw else None


def load_json(path: Path | None, default):
    if path is None or not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def load_inbox() -> list[dict]:
    return load_json(inbox_path(), [])


def load_calendar() -> list[dict]:
    return load_json(calendar_path(), [])


def load_budget() -> dict:
    return load_json(budget_path(), {})
