"""
The tools JARVIS can reach for. Every tool returns exactly two things:
  spoken - one or two sentences, said out loud
  card   - a dict with the detail, shown on screen
Never the same text in both.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

import data as data_module
import memory as memory_module
import vault as vault_module

FIELD_RE = {
    "due": re.compile(r"^Due:\s*(.+)$", re.MULTILINE),
    "weight": re.compile(r"^Weight:\s*(\d+)%", re.MULTILINE),
    "status": re.compile(r"^Status:\s*(.+)$", re.MULTILINE),
    "class": re.compile(r"^Class:\s*\[\[([^\]]+)\]\]", re.MULTILINE),
}

DONE_STATUSES = {"submitted", "graded"}


def _parse_assignment(note: vault_module.Note) -> dict:
    out = {"title": note.title, "path": note.path}
    for key, pattern in FIELD_RE.items():
        m = pattern.search(note.content)
        out[key] = m.group(1).strip() if m else None
    return out


# ---------------------------------------------------------------- search_brain

def search_brain(query: str) -> dict:
    v = vault_module.get_vault()
    hits = v.search(query, limit=3)
    if not hits:
        return {
            "spoken": "Nothing in your files matches that, sir.",
            "card": {"tool": "search_brain", "query": query, "matches": []},
        }
    top_titles = [n.title for n, _ in hits]
    if len(hits) == 1:
        spoken = f"Found it in {top_titles[0]}, sir."
    else:
        spoken = f"Found it across {len(hits)} files: {', '.join(top_titles)}."
    matches = [
        {
            "title": n.title,
            "path": n.path,
            "type": n.type,
            "snippet": (n.content.strip()[:280] + ("…" if len(n.content.strip()) > 280 else "")),
        }
        for n, _ in hits
    ]
    return {"spoken": spoken, "card": {"tool": "search_brain", "query": query, "matches": matches}}


# --------------------------------------------------------------- research_web

def research_web(query: str) -> dict:
    try:
        url = "https://duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
        req = urllib.request.Request(url, headers={"User-Agent": "jarvis-assistant/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError) as e:
        return {
            "spoken": "Web research isn't reachable right now, sir.",
            "card": {"tool": "research_web", "query": query, "error": str(e)},
        }

    m = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', html, re.DOTALL)
    snippet = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else None
    title_m = re.search(r'class="result__a"[^>]*>(.*?)</a>', html, re.DOTALL)
    title = re.sub(r"<[^>]+>", "", title_m.group(1)).strip() if title_m else query

    if not snippet:
        return {
            "spoken": "Came up empty on that one, sir.",
            "card": {"tool": "research_web", "query": query, "results": []},
        }

    budget = data_module.load_budget()
    landed = None
    if budget and re.search(r"\$\d|price|cost|cheap|expensive", query, re.IGNORECASE):
        price_m = re.search(r"\$\s?([\d,]+(?:\.\d+)?)", snippet)
        if price_m:
            price = float(price_m.group(1).replace(",", ""))
            buffer_remaining = budget.get("buffer_remaining")
            if buffer_remaining is not None:
                delta = buffer_remaining - price
                landed = (
                    f"against your ${buffer_remaining} buffer, that leaves "
                    f"${delta:.0f}" if delta >= 0 else
                    f"that's ${abs(delta):.0f} over your ${buffer_remaining} buffer"
                )

    spoken = f"{title}: {snippet[:140]}"
    if landed:
        spoken += f" — {landed}."
    else:
        spoken += "."

    return {
        "spoken": spoken,
        "card": {
            "tool": "research_web", "query": query, "title": title,
            "snippet": snippet, "landed_on_your_numbers": landed,
        },
    }


# ---------------------------------------------------------------- read_inbox

def read_inbox() -> dict:
    v = vault_module.get_vault()
    inbox = data_module.load_inbox()
    if not inbox:
        return {
            "spoken": "Your inbox is empty, sir — or not connected.",
            "card": {"tool": "read_inbox", "messages": []},
        }

    unread = [m for m in inbox if not m.get("read")]
    messages = []
    for m in inbox:
        already_known = False
        matched_note = None
        explicit = m.get("matches_note")
        if explicit:
            already_known = explicit.lower() in v.by_title
            matched_note = explicit if already_known else None
        else:
            hits = v.search(m.get("subject", ""), limit=1)
            if hits and hits[0][1] >= 3.0:
                already_known, matched_note = True, hits[0][0].title
        messages.append({
            "from": m.get("from"), "subject": m.get("subject"), "date": m.get("date"),
            "snippet": m.get("snippet"), "read": bool(m.get("read")),
            "already_in_notes": already_known, "matched_note": matched_note,
        })

    if unread:
        spoken = f"{len(unread)} unread, sir. Top one: {unread[0].get('subject')}."
    else:
        spoken = "Nothing unread, sir."

    return {"spoken": spoken, "card": {"tool": "read_inbox", "messages": messages}}


# ----------------------------------------------------------------- brief_me

def brief_me() -> dict:
    v = vault_module.get_vault()
    calendar = sorted(data_module.load_calendar(), key=lambda e: (e.get("date", ""), e.get("start", "")))
    inbox = data_module.load_inbox()
    unread_count = sum(1 for m in inbox if not m.get("read"))

    assignments = [_parse_assignment(n) for n in v.notes.values() if n.type == "assignments"]
    slipping = [
        a for a in assignments
        if a.get("due") and (a.get("status") or "").lower() not in DONE_STATUSES
    ]
    slipping.sort(key=lambda a: a["due"])

    spoken_parts = []
    if calendar:
        spoken_parts.append(f"{len(calendar)} on the calendar, next up {calendar[0]['title']}")
    if unread_count:
        spoken_parts.append(f"{unread_count} unread")
    if slipping:
        spoken_parts.append(f"{slipping[0]['title']} due {slipping[0]['due']}")
    spoken = "; ".join(spoken_parts) + ", sir." if spoken_parts else "Nothing on the board, sir."

    return {
        "spoken": spoken,
        "card": {
            "tool": "brief_me",
            "calendar": calendar,
            "unread_count": unread_count,
            "slipping": slipping[:5],
        },
    }


# ------------------------------------------------------------------ remember

def remember(fact: str) -> dict:
    path = memory_module.remember(fact)
    return {
        "spoken": f'Written down, sir: "{fact.strip()}"',
        "card": {"tool": "remember", "file": path.name, "fact": fact.strip()},
    }


# ----------------------------------------------------------------- plan_day

def plan_day() -> dict:
    v = vault_module.get_vault()
    assignments = [_parse_assignment(n) for n in v.notes.values() if n.type == "assignments"]
    open_items = [
        a for a in assignments
        if a.get("due") and (a.get("status") or "").lower() not in DONE_STATUSES
    ]

    def sort_key(a: dict):
        try:
            due = datetime.strptime(a["due"], "%Y-%m-%d")
        except ValueError:
            due = datetime.max
        weight = -(int(a["weight"]) if a.get("weight") else 0)
        return (due, weight)

    open_items.sort(key=sort_key)
    top5 = open_items[:5]

    if not top5:
        return {
            "spoken": "Nothing open on your plate, sir.",
            "card": {"tool": "plan_day", "items": []},
        }

    lead = top5[0]
    spoken = f"Top of the list: {lead['title']}, due {lead['due']}."
    if len(top5) > 1:
        spoken += f" {len(top5) - 1} more behind it."

    return {"spoken": spoken, "card": {"tool": "plan_day", "items": top5}}


TOOLS = {
    "search_brain": {
        "fn": search_brain,
        "description": "Find a specific fact from Zane's own files. Always names the source file(s).",
        "params": {"query": "what to look for"},
    },
    "research_web": {
        "fn": research_web,
        "description": "Look something up outside Zane's files, landed back on his own numbers where relevant.",
        "params": {"query": "what to look up"},
    },
    "read_inbox": {
        "fn": read_inbox,
        "description": "Read-only inbox check: who wrote, what about, whether it's already reflected in his notes.",
        "params": {},
    },
    "brief_me": {
        "fn": brief_me,
        "description": "Calendar, unread mail, and what's slipping, in one pass.",
        "params": {},
    },
    "remember": {
        "fn": remember,
        "description": "Write one fact to a new dated file in memory/. Only when Zane asks, or tells you something that will matter in three months.",
        "params": {"fact": "the fact to remember, in Zane's words"},
    },
    "plan_day": {
        "fn": plan_day,
        "description": "Five items maximum: what's open, ordered by soonest due date and highest weight.",
        "params": {},
    },
}


def call_tool(name: str, args: dict) -> dict:
    spec = TOOLS.get(name)
    if not spec:
        return {"spoken": "That tool doesn't exist, sir.", "card": {"tool": name, "error": "unknown tool"}}
    fn = spec["fn"]
    try:
        if spec["params"]:
            return fn(*[args.get(p, "") for p in spec["params"]])
        return fn()
    except Exception as e:  # tool failures must degrade loudly, not crash the turn
        return {
            "spoken": f"That tool hit a snag, sir: {e}",
            "card": {"tool": name, "error": str(e)},
        }
