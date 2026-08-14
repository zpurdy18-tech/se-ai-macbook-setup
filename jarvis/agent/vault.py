"""
Knowledge graph and search index, built on top of agent.data.

This module never touches the filesystem directly -- it only calls the
safe read functions exposed by data.py, then builds an in-memory graph:
one node per document, one edge per [[wikilink]].
"""

from __future__ import annotations

import re
import threading
from collections import deque
from dataclasses import dataclass, field

from . import data

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:\|[^\]]*)?\]\]")
TITLE_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
WORD_RE = re.compile(r"[A-Za-z0-9']+")


@dataclass
class Node:
    id: str
    filename: str
    ext: str
    title: str
    content: str
    path: str
    links: list[str] = field(default_factory=list)       # titles this node links to
    backlinks: list[str] = field(default_factory=list)    # ids that link to this node
    link_ids: list[str] = field(default_factory=list)     # resolved edge targets (ids)
    word_count: int = 0
    mtime: float = 0.0
    frontmatter: dict = field(default_factory=dict)
    extraction_failed: bool = False
    degree: int = 0


class Vault:
    def __init__(self):
        self._lock = threading.Lock()
        self.nodes: dict[str, Node] = {}
        self._title_to_id: dict[str, str] = {}
        self.edges: list[tuple[str, str]] = []
        self.mode = "demo"

    # -- indexing -----------------------------------------------------

    def reindex(self):
        with self._lock:
            data.build_path_index()
            nodes: dict[str, Node] = {}
            title_to_id: dict[str, str] = {}

            for doc in data.iter_documents():
                frontmatter, body = _parse_frontmatter(doc["content"])
                title = frontmatter.get("title") or _extract_title(body) or _title_from_filename(doc["filename"])
                links = WIKILINK_RE.findall(body)
                node = Node(
                    id=doc["id"],
                    filename=doc["filename"],
                    ext=doc["ext"],
                    title=title,
                    content=body,
                    path=doc["path"],
                    links=[l.strip() for l in links],
                    word_count=len(WORD_RE.findall(body)),
                    mtime=doc["mtime"],
                    frontmatter=frontmatter,
                    extraction_failed=doc.get("extraction_failed", False),
                )
                nodes[node.id] = node
                title_to_id[title.lower()] = node.id
                title_to_id[node.filename.lower()] = node.id
                title_to_id[node.filename.rsplit(".", 1)[0].lower()] = node.id

            edges: list[tuple[str, str]] = []
            for node in nodes.values():
                for link_title in node.links:
                    target_id = title_to_id.get(link_title.strip().lower())
                    if target_id and target_id != node.id:
                        node.link_ids.append(target_id)
                        nodes[target_id].backlinks.append(node.id)
                        edges.append((node.id, target_id))

            for node in nodes.values():
                node.degree = len(set(node.link_ids)) + len(set(node.backlinks))

            self.nodes = nodes
            self._title_to_id = title_to_id
            self.edges = edges
            self.mode = "demo" if data.is_demo() else "real"

    # -- stats ----------------------------------------------------------

    def counts(self) -> dict:
        by_ext = {"md": 0, "txt": 0, "pdf": 0}
        for n in self.nodes.values():
            if n.ext in (".md", ".markdown"):
                by_ext["md"] += 1
            elif n.ext == ".txt":
                by_ext["txt"] += 1
            elif n.ext == ".pdf":
                by_ext["pdf"] += 1
        return {
            "total": len(self.nodes),
            "markdown": by_ext["md"],
            "text": by_ext["txt"],
            "pdf": by_ext["pdf"],
            "edges": len(self.edges),
        }

    def top_hubs(self, n: int = 10) -> list[dict]:
        ranked = sorted(self.nodes.values(), key=lambda x: x.degree, reverse=True)
        return [{"title": node.title, "links": node.degree, "id": node.id} for node in ranked[:n]]

    # -- graph API for the frontend --------------------------------------

    def graph_payload(self) -> dict:
        nodes = [
            {
                "id": n.id,
                "title": n.title,
                "filename": n.filename,
                "ext": n.ext,
                "degree": n.degree,
                "wordCount": n.word_count,
            }
            for n in self.nodes.values()
        ]
        edges = [{"source": s, "target": t} for s, t in self.edges]
        return {"nodes": nodes, "edges": edges, "mode": self.mode}

    def shortest_path(self, source_id: str, target_id: str) -> list[str] | None:
        if source_id not in self.nodes or target_id not in self.nodes:
            return None
        if source_id == target_id:
            return [source_id]
        adjacency: dict[str, set[str]] = {nid: set() for nid in self.nodes}
        for s, t in self.edges:
            adjacency[s].add(t)
            adjacency[t].add(s)

        visited = {source_id}
        queue = deque([(source_id, [source_id])])
        while queue:
            current, path = queue.popleft()
            for neighbor in adjacency.get(current, ()):
                if neighbor in visited:
                    continue
                if neighbor == target_id:
                    return path + [neighbor]
                visited.add(neighbor)
                queue.append((neighbor, path + [neighbor]))
        return None

    # -- search -----------------------------------------------------------

    def search(self, query: str, limit: int = 5) -> list[dict]:
        query = query.strip()
        if not query:
            return []
        q_lower = query.lower()
        q_words = set(w.lower() for w in WORD_RE.findall(query))
        results = []
        for node in self.nodes.values():
            score = 0.0
            content_lower = node.content.lower()
            title_lower = node.title.lower()

            if q_lower in title_lower:
                score += 8
            if q_lower in node.filename.lower():
                score += 6
            if q_lower and q_lower in content_lower:
                score += 4

            content_words = set(w.lower() for w in WORD_RE.findall(node.content))
            overlap = q_words & content_words
            score += len(overlap) * 1.0
            title_overlap = q_words & set(w.lower() for w in WORD_RE.findall(node.title))
            score += len(title_overlap) * 2.0

            if score > 0:
                results.append((score, node))

        results.sort(key=lambda pair: pair[0], reverse=True)
        out = []
        for score, node in results[:limit]:
            out.append({
                "id": node.id,
                "title": node.title,
                "filename": node.filename,
                "excerpt": _excerpt(node.content, query),
                "score": score,
                "related": [self.nodes[i].filename for i in node.link_ids[:3] if i in self.nodes],
                "extraction_failed": node.extraction_failed,
            })
        return out

    def get_node(self, node_id: str) -> Node | None:
        return self.nodes.get(node_id)


def _parse_frontmatter(content: str) -> tuple[dict, str]:
    match = FRONTMATTER_RE.match(content)
    if not match:
        return {}, content
    raw = match.group(1)
    fm = {}
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        fm[key.strip().lower()] = value.strip()
    body = content[match.end():]
    return fm, body


def _extract_title(content: str) -> str | None:
    match = TITLE_RE.search(content)
    return match.group(1).strip() if match else None


def _title_from_filename(filename: str) -> str:
    return filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()


def _excerpt(content: str, query: str, width: int = 160) -> str:
    if not content:
        return ""
    lower = content.lower()
    idx = lower.find(query.lower())
    if idx == -1:
        return content[:width].strip() + ("…" if len(content) > width else "")
    start = max(0, idx - width // 2)
    end = min(len(content), idx + width // 2)
    snippet = content[start:end].strip()
    return ("…" if start > 0 else "") + snippet + ("…" if end < len(content) else "")


VAULT = Vault()
