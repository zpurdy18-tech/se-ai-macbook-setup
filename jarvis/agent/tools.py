"""
Tool implementations. Every tool returns {"spoken": str, "card": dict}.

Tools never invent data. If something is unknown or a service is
disconnected, they say so instead of guessing.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from . import data, memory, vault

TOOL_NAMES = ["search_brain", "research_web", "read_inbox", "brief_me", "remember", "plan_day"]


# ---------------------------------------------------------------------------
# search_brain
# ---------------------------------------------------------------------------

def search_brain(query: str) -> dict:
    results = vault.VAULT.search(query, limit=5)
    if not results:
        return {
            "spoken": "I don't know. Nothing in your files matches that.",
            "card": {"query": query, "answer": None, "source": None, "related": []},
        }

    top = results[0]
    node = vault.VAULT.get_node(top["id"])

    due = node.frontmatter.get("due") if node else None
    if due and re.search(r"\bdue\b|\bdeadline\b|\bwhen\b", query, re.IGNORECASE):
        answer = f"{node.title} is due {due}."
    else:
        answer = top["excerpt"]

    sources = [r["filename"] for r in results[:3]]
    spoken = f"{answer} Source: {top['filename']}."
    if top.get("extraction_failed"):
        spoken += " Note: this file could not be fully indexed."

    return {
        "spoken": spoken,
        "card": {
            "query": query,
            "answer": answer,
            "source": top["filename"],
            "related": [r["filename"] for r in results[1:4]],
            "all_sources": sources,
            "extraction_failed": top.get("extraction_failed", False),
        },
    }


# ---------------------------------------------------------------------------
# research_web
# ---------------------------------------------------------------------------

def research_web(query: str, local_context: dict | None = None) -> dict:
    api_key = os.environ.get("WEB_SEARCH_API_KEY")
    if not api_key:
        return {
            "spoken": "Web research is unavailable. No search API is configured.",
            "card": {"query": query, "results": [], "unavailable": True},
        }

    url = "https://api.search.brave.com/res/v1/web/search?q=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={"X-Subscription-Token": api_key, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError):
        return {
            "spoken": "Web research is unavailable right now.",
            "card": {"query": query, "results": [], "unavailable": True},
        }

    results = []
    for item in payload.get("web", {}).get("results", [])[:3]:
        results.append({"title": item.get("title"), "url": item.get("url"), "snippet": item.get("description")})

    if not results:
        return {
            "spoken": "No web results found.",
            "card": {"query": query, "results": [], "unavailable": False},
        }

    top = results[0]
    spoken = f"{top['title']}: {top['snippet']}" if top.get("snippet") else top["title"]
    return {
        "spoken": spoken,
        "card": {"query": query, "results": results, "unavailable": False},
    }


# ---------------------------------------------------------------------------
# read_inbox
# ---------------------------------------------------------------------------

def _match_note_for_sender(sender: str) -> str | None:
    sender_lower = sender.lower()
    for node in vault.VAULT.nodes.values():
        if node.title.lower() in sender_lower or node.filename.lower().split(".")[0] in sender_lower:
            return node.title
    return None


def read_inbox() -> dict:
    inbox = data.read_inbox_messages()
    gmail, outlook = inbox["gmail"], inbox["outlook"]

    if gmail["status"] == "offline" and outlook["status"] == "offline":
        return {
            "spoken": "EMAIL OFFLINE. Neither Gmail nor Outlook is connected.",
            "card": {"gmail": "EMAIL OFFLINE", "outlook": "EMAIL OFFLINE", "messages": []},
        }

    all_messages = []
    for provider, bucket in (("gmail", gmail), ("outlook", outlook)):
        for m in bucket.get("messages", []):
            matched = _match_note_for_sender(m.get("from", ""))
            all_messages.append({
                "provider": provider,
                "from": m.get("from"),
                "subject": m.get("subject"),
                "snippet": m.get("snippet"),
                "important": m.get("important", False),
                "matched_note": matched,
            })

    important = [m for m in all_messages if m["important"]]
    lines = [f"{i+1}. {m['from']} — {m['subject']}" for i, m in enumerate(important[:5])]
    if important:
        spoken = f"{len(important)} email{'s' if len(important) != 1 else ''} need attention.\n" + "\n".join(lines)
    else:
        spoken = "No emails need attention right now."

    return {
        "spoken": spoken,
        "card": {
            "gmail": "EMAIL OFFLINE" if gmail["status"] == "offline" else gmail["status"].upper(),
            "outlook": "EMAIL OFFLINE" if outlook["status"] == "offline" else outlook["status"].upper(),
            "important": important,
            "messages": all_messages,
        },
    }


# ---------------------------------------------------------------------------
# brief_me
# ---------------------------------------------------------------------------

def _upcoming_deadlines(days: int = 7) -> list[dict]:
    today = datetime.date.today()
    out = []
    for node in vault.VAULT.nodes.values():
        due_raw = node.frontmatter.get("due")
        if not due_raw:
            continue
        try:
            due_date = datetime.date.fromisoformat(due_raw)
        except ValueError:
            continue
        delta = (due_date - today).days
        if -1 <= delta <= days:
            out.append({"title": node.title, "due": due_raw, "days_out": delta, "filename": node.filename})
    out.sort(key=lambda d: d["days_out"])
    return out


def brief_me() -> dict:
    deadlines = _upcoming_deadlines()
    inbox = read_inbox()
    important_count = len(inbox["card"].get("important", []))
    email_status = inbox["card"]["gmail"] if inbox["card"]["gmail"] != "EMAIL OFFLINE" else inbox["card"]["outlook"]

    lines = []
    if deadlines:
        lines.append(f"{len(deadlines)} deadline{'s' if len(deadlines) != 1 else ''} this week.")
        for d in deadlines[:3]:
            when = "today" if d["days_out"] == 0 else f"in {d['days_out']} days" if d["days_out"] > 0 else "overdue"
            lines.append(f"- {d['title']} — {when}")
    else:
        lines.append("No deadlines logged in your notes for the next week.")

    if important_count:
        lines.append(f"{important_count} email{'s' if important_count != 1 else ''} need attention.")
    elif inbox["card"]["gmail"] == "EMAIL OFFLINE" and inbox["card"]["outlook"] == "EMAIL OFFLINE":
        lines.append("EMAIL OFFLINE.")
    else:
        lines.append("Inbox is clear.")

    lines.append("CALENDAR OFFLINE. No calendar is connected.")

    spoken = " ".join(lines[:3])

    return {
        "spoken": spoken,
        "card": {
            "deadlines": deadlines,
            "email_important_count": important_count,
            "email_status": "EMAIL OFFLINE" if important_count == 0 and inbox["card"]["gmail"] == "EMAIL OFFLINE" and inbox["card"]["outlook"] == "EMAIL OFFLINE" else "OK",
            "calendar_status": "CALENDAR OFFLINE",
            "summary_lines": lines,
        },
    }


# ---------------------------------------------------------------------------
# plan_day
# ---------------------------------------------------------------------------

def plan_day() -> dict:
    today = datetime.date.today()
    candidates = []

    for node in vault.VAULT.nodes.values():
        due_raw = node.frontmatter.get("due")
        if not due_raw:
            continue
        try:
            due_date = datetime.date.fromisoformat(due_raw)
        except ValueError:
            continue
        delta = (due_date - today).days
        if delta < -7 or delta > 14:
            continue
        importance = node.frontmatter.get("importance", "medium")
        weight = {"high": 0, "medium": 1, "low": 2}.get(importance, 1)
        candidates.append({
            "title": node.title,
            "due": due_raw,
            "days_out": delta,
            "weight": weight,
            "filename": node.filename,
        })

    for task in data.demo_tasks():
        due_raw = task.get("due")
        try:
            due_date = datetime.date.fromisoformat(due_raw) if due_raw else None
        except ValueError:
            due_date = None
        delta = (due_date - today).days if due_date else 30
        candidates.append({
            "title": task.get("title", "Task"),
            "due": due_raw,
            "days_out": delta,
            "weight": {"high": 0, "medium": 1, "low": 2}.get(task.get("importance", "medium"), 1),
            "filename": None,
        })

    candidates.sort(key=lambda c: (c["days_out"], c["weight"]))
    top5 = candidates[:5]

    if not top5:
        return {
            "spoken": "Nothing with a logged deadline. Nothing to plan from.",
            "card": {"items": []},
        }

    lines = []
    for i, c in enumerate(top5, start=1):
        when = "today" if c["days_out"] == 0 else (
            "overdue" if c["days_out"] < 0 else f"due {c['due']}" if c["due"] else "no date"
        )
        lines.append(f"{i}. {c['title']} — {when}")

    spoken = lines[0].split(". ", 1)[1] if len(lines) == 1 else f"Top priority: {top5[0]['title']}. {len(top5)} items total."

    return {
        "spoken": spoken,
        "card": {"items": top5, "display_lines": lines},
    }


# ---------------------------------------------------------------------------
# remember
# ---------------------------------------------------------------------------

REMEMBER_STRIP_RE = re.compile(r"^\s*(please\s+)?remember\s+(that\s+|to\s+)?", re.IGNORECASE)


def remember(message: str) -> dict:
    fact = REMEMBER_STRIP_RE.sub("", message).strip()
    if not fact:
        return {
            "spoken": "Remember what?",
            "card": {"saved": False, "fact": None},
        }
    summary = fact if len(fact) <= 60 else fact[:57] + "..."
    result = memory.remember(fact, summary=summary)
    return {
        "spoken": f"Remembered: {fact}",
        "card": {"saved": True, "fact": fact, "filename": result["filename"]},
    }
