"""
Conversation memory (short-term, in-process) and intent routing.

Routing is always deterministic -- normal conversation should never
accidentally trigger a tool, and tools should fire reliably whether or not
an LLM is configured. The LLM (when configured) is only used to phrase
plain conversational replies and to help resolve short follow-ups like
"why" or "what about the second one" against recent turns.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

MAX_TURNS = 10  # remembered exchanges (user+assistant pairs)

AGENT_DIR = Path(__file__).resolve().parent
JARVIS_ROOT = AGENT_DIR.parent
CLAUDE_MD_PATH = JARVIS_ROOT / "CLAUDE.md"

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_MODEL = "claude-sonnet-5"

_last_llm_error: str | None = None


def model_configured() -> bool:
    return bool(os.environ.get("LLM_API_KEY"))


def model_status() -> str:
    if not model_configured():
        return "offline"
    return "offline" if _last_llm_error else "online"


class ConversationHistory:
    def __init__(self):
        self.turns: list[dict] = []

    def add_user(self, text: str):
        self.turns.append({"role": "user", "text": text})
        self._trim()

    def add_assistant(self, text: str, tool: str | None = None, card: dict | None = None):
        self.turns.append({"role": "assistant", "text": text, "tool": tool, "card": card})
        self._trim()

    def _trim(self):
        # keep the last MAX_TURNS exchanges (a user+assistant pair each)
        max_messages = MAX_TURNS * 2
        if len(self.turns) > max_messages:
            self.turns = self.turns[-max_messages:]

    def last_assistant_turn(self) -> dict | None:
        for turn in reversed(self.turns):
            if turn["role"] == "assistant":
                return turn
        return None

    def as_llm_messages(self) -> list[dict]:
        return [{"role": t["role"], "content": t["text"]} for t in self.turns]


HISTORY = ConversationHistory()


# ---------------------------------------------------------------------------
# Intent routing
# ---------------------------------------------------------------------------

FOLLOWUP_RE = re.compile(
    r"^(why|why not|why is that|what about|which one|that one|the (first|second|third) one|"
    r"and (that|this)|ok(ay)?|go on|tell me more|what do you (think|mean))\b",
    re.IGNORECASE,
)

GREETING_RE = re.compile(
    r"^(hi|hello|hey|yo|sup|good (morning|afternoon|evening)|can you hear me|are you (there|listening)|"
    r"what('?s| is) up|how('?s| is) it going)\b",
    re.IGNORECASE,
)

REMEMBER_RE = re.compile(r"\bremember\b", re.IGNORECASE)
BRIEF_RE = re.compile(r"\bbrief( me)?\b|\bdaily brief(ing)?\b|\bwhat'?s (going on|happening) today\b", re.IGNORECASE)
PLAN_RE = re.compile(r"\bplan (my|the) day\b|\bplan today\b|\bwhat should i (do|work on)\b|\btop priorit", re.IGNORECASE)
INBOX_RE = re.compile(r"\binbox\b|\bemails?\b.*\battention\b|\bcheck (my )?email\b|\bread (my )?email\b|\bwhat emails?\b", re.IGNORECASE)
WEB_RE = re.compile(r"\bsearch the web\b|\blook up\b|\bgoogle\b|\bresearch\b|\bprice of\b|\bcost of\b|\bhow much (is|does)\b", re.IGNORECASE)
BRAIN_HINT_RE = re.compile(
    r"\bdue\b|\bdeadline\b|\bproject\b|\bclient\b|\bassignment\b|\bclass\b|\bnote(s)?\b|"
    r"\bfile(s)?\b|\bwhen is\b|\bwhat is\b|\bfind\b|\bsearch\b|\bmy notes\b",
    re.IGNORECASE,
)


def classify_intent(message: str, history: ConversationHistory) -> str:
    """Returns one of: chat, search_brain, research_web, read_inbox, brief_me, plan_day, remember."""
    text = message.strip()
    if not text:
        return "chat"

    if GREETING_RE.match(text):
        return "chat"

    if FOLLOWUP_RE.match(text) and len(text.split()) <= 8:
        return "chat"

    if REMEMBER_RE.search(text):
        return "remember"

    if BRIEF_RE.search(text):
        return "brief_me"

    if PLAN_RE.search(text):
        return "plan_day"

    if INBOX_RE.search(text):
        return "read_inbox"

    if WEB_RE.search(text):
        return "research_web"

    if BRAIN_HINT_RE.search(text) or text.endswith("?"):
        return "search_brain"

    return "chat"


# ---------------------------------------------------------------------------
# LLM-backed chat (optional). Falls back to deterministic replies.
# ---------------------------------------------------------------------------

def _load_claude_md() -> str:
    if CLAUDE_MD_PATH.exists():
        try:
            return CLAUDE_MD_PATH.read_text(encoding="utf-8")
        except OSError:
            return ""
    return ""


PROMPT_MD_PATH = AGENT_DIR / "prompt.md"


def _load_system_prompt_template() -> str:
    if PROMPT_MD_PATH.exists():
        try:
            return PROMPT_MD_PATH.read_text(encoding="utf-8")
        except OSError:
            pass
    return "You are JARVIS, Zane's personal AI operating system.\n\n{claude_md}"


def call_llm(user_message: str, history: ConversationHistory) -> str | None:
    """Call the configured LLM for a plain conversational reply.

    Returns None if the model is not configured or the call fails --
    callers must fall back to deterministic behavior and show
    MODEL OFFLINE, never pretend a fallback reply came from a model.
    """
    global _last_llm_error
    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        return None

    system = _load_system_prompt_template().format(claude_md=_load_claude_md())
    messages = history.as_llm_messages()
    if not messages or messages[-1]["content"] != user_message:
        messages.append({"role": "user", "content": user_message})

    payload = json.dumps({
        "model": ANTHROPIC_MODEL,
        "max_tokens": 300,
        "system": system,
        "messages": messages,
    }).encode("utf-8")

    req = urllib.request.Request(
        ANTHROPIC_URL,
        data=payload,
        method="POST",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        _last_llm_error = None
        blocks = data.get("content", [])
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        return text.strip() or None
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError, KeyError):
        _last_llm_error = "unreachable"
        return None


def deterministic_reply(message: str, history: ConversationHistory) -> str:
    """Local, non-LLM conversational fallback. Handles small talk and
    simple follow-ups using recent turns, without ever pretending to be
    a model response."""
    text = message.strip()
    lower = text.lower()

    if GREETING_RE.match(text):
        return "Here. What do you need?"

    if FOLLOWUP_RE.match(text):
        last = history.last_assistant_turn()
        if last and last.get("text"):
            return f"Following up on: \"{last['text']}\" — model is offline, so I can't reason further about that. Ask me directly and I'll route it to a tool if I can."
        return "Not sure what that's referring to. Ask me directly."

    if "thank" in lower:
        return "Done."

    return "Model offline. I can still search your files, check your inbox, brief you, plan your day, or remember something — ask directly."
