#!/usr/bin/env python3
"""
JARVIS — HTTP server + API. Python standard library only.

Serves the UI from ../ui and exposes:
  GET  /api/status   -> what's available (model, voice, demo/real)
  GET  /api/graph    -> the vault as nodes/edges
  GET  /api/note     -> ?id=<note id>, full note detail for the inspector
  GET  /api/memory   -> recently remembered facts
  POST /api/chat     -> {message, history} -> {spoken, card, tool, model_used}
  POST /api/speak    -> {text} -> audio/mpeg bytes
  POST /api/listen   -> raw audio bytes -> {transcript}
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

AGENT_DIR = Path(__file__).resolve().parent
JARVIS_DIR = AGENT_DIR.parent
UI_DIR = JARVIS_DIR / "ui"

sys.path.insert(0, str(AGENT_DIR))
import data as data_module          # noqa: E402
import memory as memory_module      # noqa: E402
import tools as tools_module        # noqa: E402
import vault as vault_module        # noqa: E402
import voice as voice_module        # noqa: E402

PORT = int(os.environ.get("JARVIS_PORT", "8420"))
PROMPT_PATH = AGENT_DIR / "prompt.md"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-4-5-20250929"
HISTORY_TURNS = 10

TOOL_NAMES = list(tools_module.TOOLS.keys())

GREETING_RE = re.compile(
    r"^\s*(hey|hi|hello|yo|sup|good (morning|afternoon|evening)|what'?s up|"
    r"can you hear me|are you there|how are you|who are you|why\??|thanks|thank you|"
    r"what do you think)\b",
    re.IGNORECASE,
)


def load_env_file():
    env_path = JARVIS_DIR / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def model_available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def _system_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8") if PROMPT_PATH.exists() else "You are JARVIS."


def _call_anthropic(system: str, messages: list[dict]) -> str:
    key = os.environ["ANTHROPIC_API_KEY"]
    model = os.environ.get("ANTHROPIC_MODEL", DEFAULT_MODEL)
    payload = json.dumps({
        "model": model,
        "max_tokens": 400,
        "system": system,
        "messages": messages,
    }).encode("utf-8")
    req = urllib.request.Request(
        ANTHROPIC_URL, data=payload, method="POST",
        headers={
            "x-api-key": key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return "".join(block.get("text", "") for block in body.get("content", []))


ROUTER_INSTRUCTIONS = (
    "\n\nRespond with ONLY a JSON object, no prose, no code fences. Schema:\n"
    '{"action": "conversation" | "tool", '
    f'"tool": one of {TOOL_NAMES} or null, '
    '"args": {...tool arguments...} or {}, '
    '"reply": string}\n'
    "\"reply\" is required when action is \"conversation\" — it is exactly what "
    "gets spoken aloud, so it must already follow your voice rules (one or two "
    "sentences, in character). When action is \"tool\", reply can be empty; the "
    "tool's own spoken line is used instead."
)


def route_with_model(message: str, history: list[dict]) -> dict:
    system = _system_prompt() + ROUTER_INSTRUCTIONS
    messages = history[-HISTORY_TURNS:] + [{"role": "user", "content": message}]
    raw = _call_anthropic(system, messages)
    try:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        parsed = json.loads(match.group(0) if match else raw)
    except (json.JSONDecodeError, AttributeError):
        return {"spoken": raw.strip() or "I didn't quite catch that, sir.", "card": None, "tool": None}

    if parsed.get("action") == "tool" and parsed.get("tool") in tools_module.TOOLS:
        result = tools_module.call_tool(parsed["tool"], parsed.get("args") or {})
        return {"spoken": result["spoken"], "card": result["card"], "tool": parsed["tool"]}

    return {"spoken": parsed.get("reply") or "Go on, sir.", "card": None, "tool": None}


def route_without_model(message: str) -> dict:
    """No LLM reachable: decide conversation vs. tool by scoring the message,
    never by pretending keyword matching is the model talking."""
    text = message.lower()

    intent_map = [
        (re.compile(r"\bremember\b"), "remember", {"fact": re.sub(r".*?\bremember\b\s*(that)?\s*", "", message, flags=re.IGNORECASE)}),
        (re.compile(r"\bplan\b.*\bday\b|\bwhat should i (work on|do)\b"), "plan_day", {}),
        (re.compile(r"\bbrief\b|\bwhat.?s (up|today|going on)\b"), "brief_me", {}),
        (re.compile(r"\binbox\b|\bemail\b|\bmessages?\b"), "read_inbox", {}),
        (re.compile(r"\blook up\b|\bresearch\b|\bhow much (is|does)\b|\bprice of\b"), "research_web", {"query": message}),
    ]
    for pattern, tool_name, args in intent_map:
        if pattern.search(text):
            result = tools_module.call_tool(tool_name, args)
            return {"spoken": result["spoken"], "card": result["card"], "tool": tool_name}

    v = vault_module.get_vault()
    if GREETING_RE.match(message) and v.route_score(message) < 0.15:
        return {"spoken": "Model's offline, sir, but I'm listening.", "card": None, "tool": None}

    if v.route_score(message) > 0.1:
        result = tools_module.call_tool("search_brain", {"query": message})
        return {"spoken": result["spoken"], "card": result["card"], "tool": "search_brain"}

    return {
        "spoken": "Model's offline, sir — I can still search your notes, brief you, or plan your day.",
        "card": None, "tool": None,
    }


def handle_chat(message: str, history: list[dict]) -> dict:
    if model_available():
        try:
            result = route_with_model(message, history)
            result["model_used"] = True
            return result
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as e:
            result = route_without_model(message)
            result["model_used"] = False
            result["model_error"] = str(e)
            return result
    result = route_without_model(message)
    result["model_used"] = False
    return result


class Handler(BaseHTTPRequestHandler):
    server_version = "JARVIS/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write(f"{self.address_string()} - {fmt % args}\n")

    def _send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data: bytes, content_type: str, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def _read_json(self) -> dict:
        body = self._read_body()
        return json.loads(body.decode("utf-8")) if body else {}

    def _serve_static(self, path: str):
        rel = path.lstrip("/") or "index.html"
        file_path = (UI_DIR / rel).resolve()
        if UI_DIR not in file_path.parents and file_path != UI_DIR:
            self.send_error(403)
            return
        if not file_path.exists() or not file_path.is_file():
            self.send_error(404)
            return
        content_types = {
            ".html": "text/html", ".js": "application/javascript",
            ".css": "text/css", ".json": "application/json",
            ".svg": "image/svg+xml", ".ico": "image/x-icon",
            ".png": "image/png",
        }
        ctype = content_types.get(file_path.suffix, "application/octet-stream")
        self._send_bytes(file_path.read_bytes(), ctype)

    # --------------------------------------------------------------- GET

    def do_GET(self):
        parsed = urlparse(self.path)
        path, query = parsed.path, parse_qs(parsed.query)

        if path == "/api/status":
            self._send_json({
                "demo": data_module.is_demo(),
                "model_available": model_available(),
                "voice_available": voice_module.available(),
                "note_count": len(vault_module.get_vault().notes),
                "vault_folders": [str(p) for p in vault_module.get_vault().roots],
            })
        elif path == "/api/graph":
            v = vault_module.get_vault()
            graph = v.graph_json()
            graph["counts_by_type"] = v.counts_by_type()
            graph["top_hubs"] = [
                {"id": n.id, "title": n.title, "connections": v.connection_count(n.id)}
                for n in v.top_hubs(10)
            ]
            self._send_json(graph)
        elif path == "/api/note":
            note_id = (query.get("id") or [""])[0]
            note = vault_module.get_vault().notes.get(note_id)
            if not note:
                self._send_json({"error": "not found"}, 404)
                return
            self._send_json({
                "id": note.id, "title": note.title, "path": note.path, "type": note.type,
                "content": note.content, "links_out": note.links_out, "links_in": note.links_in,
                "warnings": note.warnings,
            })
        elif path == "/api/memory":
            self._send_json({"facts": memory_module.recent()})
        elif path.startswith("/api/"):
            self._send_json({"error": "not found"}, 404)
        else:
            self._serve_static(path)

    # -------------------------------------------------------------- POST

    def do_POST(self):
        path = urlparse(self.path).path

        if path == "/api/chat":
            payload = self._read_json()
            message = (payload.get("message") or "").strip()
            history = payload.get("history") or []
            if not message:
                self._send_json({"error": "empty message"}, 400)
                return
            self._send_json(handle_chat(message, history))

        elif path == "/api/speak":
            payload = self._read_json()
            text = (payload.get("text") or "").strip()
            try:
                audio = voice_module.text_to_speech(text)
                self._send_bytes(audio, "audio/mpeg")
            except voice_module.VoiceError as e:
                self._send_json({"error": str(e)}, 503)

        elif path == "/api/listen":
            audio_bytes = self._read_body()
            content_type = self.headers.get("Content-Type", "audio/webm")
            try:
                transcript = voice_module.speech_to_text(audio_bytes, content_type)
                self._send_json({"transcript": transcript})
            except voice_module.VoiceError as e:
                self._send_json({"error": str(e)}, 503)

        else:
            self._send_json({"error": "not found"}, 404)


def main():
    load_env_file()
    print(f"JARVIS starting — demo mode: {data_module.is_demo()}")
    v = vault_module.get_vault()
    print(f"Indexed {len(v.notes)} notes from {len(v.roots)} folder(s).")
    if not model_available():
        print("WARNING: no ANTHROPIC_API_KEY — falling back to keyword routing, no LLM conversation.")
    if not voice_module.available():
        print("WARNING: no ELEVENLABS_API_KEY — voice in/out disabled, text chat still works.")

    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Listening on http://127.0.0.1:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
