"""
Folders -> a searchable graph.

Reads only what data.py points it at. Never writes anything.
"""
from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import data as data_module

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
WORD_RE = re.compile(r"[a-z0-9]+")
STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "am", "do", "does", "did",
    "i", "you", "he", "she", "it", "we", "they", "me", "him", "her", "us", "them", "my",
    "your", "his", "its", "our", "their", "this", "that", "these", "those", "what", "which",
    "who", "whom", "why", "how", "when", "where", "can", "could", "will", "would", "should",
    "shall", "may", "might", "must", "to", "of", "in", "on", "at", "for", "with", "about",
    "and", "or", "but", "not", "no", "so", "if", "than", "then", "there", "here", "up",
    "down", "out", "just", "hear", "think", "know", "want", "got", "get", "like",
}


@dataclass
class Note:
    id: str                 # stable slug, derived from filename
    title: str
    path: str                # relative path, for citing
    type: str                 # top-level folder name, or "note" / "pdf"
    content: str
    words: int = 0
    links_out: list[str] = field(default_factory=list)   # note ids
    links_in: list[str] = field(default_factory=list)    # note ids
    warnings: list[str] = field(default_factory=list)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _extract_pdf_text(raw: bytes) -> tuple[str, list[str]]:
    """Best-effort, dependency-free PDF text extraction.

    Decompresses FlateDecode streams and pulls text out of Tj/TJ show-text
    operators. Good enough for simple, mostly-text PDFs. Anything it can't
    parse is reported as a warning rather than silently dropped.
    """
    warnings: list[str] = []
    chunks: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.DOTALL):
        blob = m.group(1)
        try:
            blob = zlib.decompress(blob)
        except zlib.error:
            continue  # not flate-compressed (e.g. an image stream); skip it
        for tm in re.finditer(rb"\((?:[^()\\]|\\.)*\)", blob):
            text = tm.group(0)[1:-1]
            text = text.replace(rb"\(", b"(").replace(rb"\)", b")").replace(rb"\\", b"\\")
            try:
                chunks.append(text.decode("latin-1"))
            except UnicodeDecodeError:
                continue
    if not chunks:
        warnings.append("could not extract text (scanned image or unsupported PDF encoding)")
    return " ".join(chunks), warnings


def _read_file(path: Path) -> tuple[str, list[str]]:
    if path.suffix.lower() == ".pdf":
        try:
            return _extract_pdf_text(path.read_bytes())
        except OSError as e:
            return "", [f"could not read PDF: {e}"]
    try:
        return path.read_text(encoding="utf-8", errors="replace"), []
    except OSError as e:
        return "", [f"could not read file: {e}"]


def _walk(root: Path):
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in data_module.SKIP_DIR_NAMES for part in path.parts):
            continue
        if path.suffix.lower() not in data_module.INDEXABLE_SUFFIXES:
            continue
        try:
            if path.stat().st_size > data_module.MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        yield path


class Vault:
    def __init__(self):
        self.notes: dict[str, Note] = {}
        self.by_title: dict[str, str] = {}   # lowercase title -> id
        self.roots: list[Path] = []

    def build(self) -> "Vault":
        self.notes.clear()
        self.by_title.clear()
        self.roots = data_module.vault_folders()

        for root in self.roots:
            for path in _walk(root):
                content, warnings = _read_file(path)
                try:
                    rel = str(path.relative_to(root))
                except ValueError:
                    rel = path.name
                top_folder = Path(rel).parts[0] if len(Path(rel).parts) > 1 else None
                note_type = (top_folder or ("pdf" if path.suffix.lower() == ".pdf" else "note")).lower()
                note_id = _slug(path.stem)
                # de-dupe ids across folders
                suffix = 1
                base_id = note_id
                while note_id in self.notes:
                    suffix += 1
                    note_id = f"{base_id}-{suffix}"

                note = Note(
                    id=note_id,
                    title=path.stem,
                    path=rel,
                    type=note_type,
                    content=content,
                    words=len(content.split()),
                    warnings=warnings,
                )
                self.notes[note_id] = note
                self.by_title[path.stem.lower()] = note_id

        self._link_wikilinks()
        return self

    def _link_wikilinks(self):
        for note in self.notes.values():
            for match in WIKILINK_RE.finditer(note.content):
                target_title = match.group(1).strip().lower()
                target_id = self.by_title.get(target_title)
                if target_id and target_id != note.id:
                    if target_id not in note.links_out:
                        note.links_out.append(target_id)
                    target = self.notes[target_id]
                    if note.id not in target.links_in:
                        target.links_in.append(note.id)

    def connection_count(self, note_id: str) -> int:
        note = self.notes.get(note_id)
        if not note:
            return 0
        return len(note.links_in) + len(note.links_out)

    def top_hubs(self, n: int = 10) -> list[Note]:
        return sorted(self.notes.values(), key=lambda nt: self.connection_count(nt.id), reverse=True)[:n]

    def counts_by_type(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for note in self.notes.values():
            counts[note.type] = counts.get(note.type, 0) + 1
        return counts

    def graph_json(self) -> dict:
        nodes = [
            {
                "id": n.id,
                "title": n.title,
                "type": n.type,
                "path": n.path,
                "connections": self.connection_count(n.id),
            }
            for n in self.notes.values()
        ]
        edges = []
        seen = set()
        for n in self.notes.values():
            for target in n.links_out:
                key = tuple(sorted((n.id, target)))
                if key in seen:
                    continue
                seen.add(key)
                edges.append({"source": n.id, "target": target})
        return {"nodes": nodes, "edges": edges}

    def search(self, query: str, limit: int = 5) -> list[tuple[Note, float]]:
        """Dependency-free keyword scoring. Used by search_brain, and by the
        fallback router when no LLM is reachable."""
        terms = [t for t in WORD_RE.findall(query.lower()) if t not in STOPWORDS and len(t) >= 3]
        if not terms:
            return []
        scored: list[tuple[Note, float]] = []
        for note in self.notes.values():
            haystack_title = note.title.lower()
            haystack_body = note.content.lower()
            score = 0.0
            for term in terms:
                if term in haystack_title:
                    score += 3.0
                score += haystack_body.count(term) * 1.0
            if score > 0:
                # normalize a little so long files don't dominate on volume alone
                score = score / (1 + note.words / 500)
                scored.append((note, score))
        scored.sort(key=lambda t: t[1], reverse=True)
        return scored[:limit]

    def route_score(self, query: str) -> float:
        """0..1-ish signal of 'this looks like it needs the vault', used by
        the keyword-only fallback router when no LLM is reachable."""
        hits = self.search(query, limit=5)
        return min(1.0, sum(s for _, s in hits) / 10.0)


_vault: Vault | None = None


def get_vault(rebuild: bool = False) -> Vault:
    global _vault
    if _vault is None or rebuild:
        _vault = Vault().build()
    return _vault


if __name__ == "__main__":
    v = get_vault()
    print(f"Indexed {len(v.notes)} notes from {len(v.roots)} folder(s).")
    for t, c in sorted(v.counts_by_type().items(), key=lambda kv: -kv[1]):
        print(f"  {t}: {c}")
    print("Top hubs:")
    for note in v.top_hubs(10):
        print(f"  {note.title}  ({v.connection_count(note.id)} links)  [{note.path}]")
    warned = [n for n in v.notes.values() if n.warnings]
    if warned:
        print(f"{len(warned)} file(s) had warnings:")
        for n in warned:
            print(f"  {n.path}: {'; '.join(n.warnings)}")
