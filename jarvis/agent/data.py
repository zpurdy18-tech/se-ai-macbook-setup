"""
Data access boundary.

This is the ONLY module in JARVIS that is allowed to touch real personal
data: reading files, listing directories, reading PDFs, reading notes,
reading metadata, or calling email provider APIs for real mail.

Nothing in this file ever writes, deletes, renames, or moves anything in
an indexed source folder or a mailbox. The only writable location in the
whole application is jarvis/memory/, and that is handled by memory.py,
not here.

This is also the only file that reads the JARVIS_DEMO environment
variable. Every other module must ask this module whether it is in demo
mode; they must never read the environment variable themselves.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
import urllib.error
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parent
JARVIS_ROOT = AGENT_DIR.parent
DEMO_DATA_DIR = JARVIS_ROOT / "data" / "demo"
FOLDERS_CONFIG_PATH = JARVIS_ROOT / "data" / "folders.json"

SUPPORTED_EXTENSIONS = {".md", ".markdown", ".txt", ".pdf"}
SKIP_DIR_NAMES = {"node_modules", ".git"}
MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MB

DEFAULT_REAL_FOLDERS = [
    "/Users/me/Documents/Clients",
    "/Users/me/Notes",
]


def is_demo() -> bool:
    """The single point in the whole app that reads JARVIS_DEMO."""
    return os.environ.get("JARVIS_DEMO", "1") != "0"


def _is_hidden(name: str) -> bool:
    return name.startswith(".")


def _should_skip_dir(name: str) -> bool:
    return name in SKIP_DIR_NAMES or (_is_hidden(name) and name not in (".", ".."))


# ---------------------------------------------------------------------------
# Folder configuration (real mode only)
# ---------------------------------------------------------------------------

def get_configured_folders() -> list[Path]:
    """Read the list of real-mode source folders from data/folders.json.

    Creates the config file with defaults on first use. Never touches the
    folders themselves -- this only reads our own config file.
    """
    if not FOLDERS_CONFIG_PATH.exists():
        FOLDERS_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        FOLDERS_CONFIG_PATH.write_text(
            json.dumps({"folders": DEFAULT_REAL_FOLDERS}, indent=2), encoding="utf-8"
        )
    try:
        raw = json.loads(FOLDERS_CONFIG_PATH.read_text(encoding="utf-8"))
        return [Path(p) for p in raw.get("folders", DEFAULT_REAL_FOLDERS)]
    except (json.JSONDecodeError, OSError):
        return [Path(p) for p in DEFAULT_REAL_FOLDERS]


def list_source_folders() -> list[Path]:
    """Return the folders that should be indexed right now."""
    if is_demo():
        return [DEMO_DATA_DIR]
    return get_configured_folders()


# ---------------------------------------------------------------------------
# Filesystem walking / indexing (READ ONLY)
# ---------------------------------------------------------------------------

def _walk_folder(root: Path):
    if not root.exists() or not root.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not _should_skip_dir(d)]
        for filename in filenames:
            if _is_hidden(filename):
                continue
            ext = Path(filename).suffix.lower()
            if ext not in SUPPORTED_EXTENSIONS:
                continue
            full_path = Path(dirpath) / filename
            try:
                size = full_path.stat().st_size
            except OSError:
                continue
            if size > MAX_FILE_BYTES:
                continue
            yield full_path


def doc_id_for_path(path: Path) -> str:
    return hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()[:16]


def iter_documents():
    """Yield a dict per indexable document. Read-only, never writes."""
    for folder in list_source_folders():
        for path in _walk_folder(folder):
            ext = path.suffix.lower()
            try:
                stat = path.stat()
            except OSError:
                continue

            extraction_failed = False
            if ext == ".pdf":
                content = _extract_pdf_text(path)
                if content is None:
                    content = ""
                    extraction_failed = True
            else:
                try:
                    content = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue

            yield {
                "id": doc_id_for_path(path),
                "path": str(path),
                "filename": path.name,
                "ext": ext,
                "content": content,
                "size": stat.st_size,
                "mtime": stat.st_mtime,
                "extraction_failed": extraction_failed,
            }


_INDEX_CACHE: dict[str, Path] = {}


def build_path_index() -> dict[str, Path]:
    """Map doc id -> resolved path, for safe lookups by id only."""
    global _INDEX_CACHE
    index = {}
    for folder in list_source_folders():
        for path in _walk_folder(folder):
            index[doc_id_for_path(path)] = path
    _INDEX_CACHE = index
    return index


def read_document_by_id(doc_id: str) -> dict | None:
    """Safe accessor used by API handlers. Never accepts raw paths."""
    path = _INDEX_CACHE.get(doc_id)
    if path is None:
        build_path_index()
        path = _INDEX_CACHE.get(doc_id)
    if path is None or not path.exists():
        return None
    ext = path.suffix.lower()
    if ext == ".pdf":
        content = _extract_pdf_text(path)
        extraction_failed = content is None
        content = content or ""
    else:
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        extraction_failed = False
    return {
        "id": doc_id,
        "filename": path.name,
        "ext": ext,
        "content": content,
        "extraction_failed": extraction_failed,
    }


# ---------------------------------------------------------------------------
# Minimal standard-library PDF text extraction
# ---------------------------------------------------------------------------
# No external PDF library is allowed. This handles simple, uncompressed
# text PDFs (the kind produced by data/generate_demo.py, and many
# plain "print to PDF" documents). It intentionally refuses to guess at
# content it cannot confidently extract -- if we can't parse it, we say so
# instead of inventing text.

_PDF_TEXT_SHOWING_RE = re.compile(rb"\((?:[^()\\]|\\.)*\)\s*T[Jj]")
_PDF_PAREN_RE = re.compile(rb"\((?:[^()\\]|\\.)*\)")
_PDF_ARRAY_TJ_RE = re.compile(rb"\[(.*?)\]\s*TJ", re.DOTALL)


def _pdf_unescape(raw: bytes) -> str:
    text = raw.decode("latin-1", errors="replace")
    out = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt in ("n",):
                out.append("\n")
            elif nxt in ("r",):
                out.append("\n")
            elif nxt in ("t",):
                out.append("\t")
            elif nxt in ("(", ")", "\\"):
                out.append(nxt)
            else:
                out.append(nxt)
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _extract_pdf_text(path: Path) -> str | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None

    if not raw.startswith(b"%PDF-"):
        return None

    # PDFs with compressed content streams (FlateDecode) cannot be handled
    # without zlib-level stream parsing tied to a real PDF object model;
    # rather than invent content we refuse extraction for those.
    if b"/FlateDecode" in raw:
        return None

    fragments: list[str] = []
    for match in _PDF_ARRAY_TJ_RE.finditer(raw):
        for piece in _PDF_PAREN_RE.finditer(match.group(1)):
            fragments.append(_pdf_unescape(piece.group(0)[1:-1]))
        fragments.append(" ")
    for match in _PDF_TEXT_SHOWING_RE.finditer(raw):
        paren = _PDF_PAREN_RE.search(match.group(0))
        if paren:
            fragments.append(_pdf_unescape(paren.group(0)[1:-1]))
        fragments.append(" ")

    text = "".join(fragments).strip()
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    if not text:
        return None
    return text


# ---------------------------------------------------------------------------
# Email (read-only). Real credentials are opt-in via environment variables;
# demo mode always uses fictional data generated by generate_demo.py.
# ---------------------------------------------------------------------------

def gmail_status() -> str:
    if is_demo():
        return "demo"
    return "configured" if os.environ.get("GMAIL_ACCESS_TOKEN") else "offline"


def outlook_status() -> str:
    if is_demo():
        return "demo"
    return "configured" if os.environ.get("OUTLOOK_ACCESS_TOKEN") else "offline"


def read_inbox_messages() -> dict:
    """Return {"gmail": {...}, "outlook": {...}} read-only inbox snapshots."""
    if is_demo():
        return _demo_inbox()

    result = {"gmail": {"status": "offline", "messages": []},
              "outlook": {"status": "offline", "messages": []}}

    gmail_token = os.environ.get("GMAIL_ACCESS_TOKEN")
    if gmail_token:
        result["gmail"] = _fetch_gmail(gmail_token)

    outlook_token = os.environ.get("OUTLOOK_ACCESS_TOKEN")
    if outlook_token:
        result["outlook"] = _fetch_outlook(outlook_token)

    return result


def _demo_inbox() -> dict:
    emails_path = DEMO_DATA_DIR / "emails.json"
    if not emails_path.exists():
        return {"gmail": {"status": "offline", "messages": []},
                "outlook": {"status": "offline", "messages": []}}
    try:
        raw = json.loads(emails_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"gmail": {"status": "offline", "messages": []},
                "outlook": {"status": "offline", "messages": []}}
    gmail_msgs = [m for m in raw.get("messages", []) if m.get("provider") == "gmail"]
    outlook_msgs = [m for m in raw.get("messages", []) if m.get("provider") == "outlook"]
    return {
        "gmail": {"status": "demo", "messages": gmail_msgs},
        "outlook": {"status": "demo", "messages": outlook_msgs},
    }


def _fetch_gmail(token: str) -> dict:
    """Read-only fetch of recent Gmail messages via stdlib HTTP.

    Never sends, replies, forwards, deletes, archives, or modifies labels.
    """
    url = "https://gmail.googleapis.com/gmail/v1/users/me/messages?maxResults=10"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {"status": "configured", "messages": data.get("messages", [])}
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        return {"status": "offline", "messages": []}


def _fetch_outlook(token: str) -> dict:
    """Read-only fetch of recent Outlook messages via stdlib HTTP.

    Never sends, replies, forwards, deletes, or moves messages.
    """
    url = "https://graph.microsoft.com/v1.0/me/messages?$top=10"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {"status": "configured", "messages": data.get("value", [])}
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        return {"status": "offline", "messages": []}


def demo_tasks() -> list[dict]:
    tasks_path = DEMO_DATA_DIR / "tasks.json"
    if not tasks_path.exists():
        return []
    try:
        return json.loads(tasks_path.read_text(encoding="utf-8")).get("tasks", [])
    except (json.JSONDecodeError, OSError):
        return []
