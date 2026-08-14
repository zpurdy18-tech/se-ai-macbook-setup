#!/usr/bin/env python3
"""
JARVIS -- Zane's personal AI operating system.

Starts a stdlib-only HTTP server, serves the frontend, and exposes the
JSON API the UI talks to. Run with:

    python3 jarvis/agent/main.py

Then open http://localhost:8000
"""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parent
JARVIS_ROOT = AGENT_DIR.parent
UI_DIR = JARVIS_ROOT / "ui"
ONBOARDING_FLAG = JARVIS_ROOT / "memory" / ".onboarded"

sys.path.insert(0, str(JARVIS_ROOT))

from agent import data, vault, tools, memory, voice, context  # noqa: E402

HOST = "127.0.0.1"
PORT = int(os.environ.get("JARVIS_PORT", "8000"))


# ---------------------------------------------------------------------------
# .env loading (stdlib only -- no python-dotenv)
# ---------------------------------------------------------------------------

def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if key and key not in os.environ:
            os.environ[key] = value


def secure_env_file(path: Path) -> None:
    if not path.exists():
        return
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except (OSError, NotImplementedError):
        pass  # e.g. Windows -- not fatal


# ---------------------------------------------------------------------------
# Startup diagnostics
# ---------------------------------------------------------------------------

def print_startup_banner() -> None:
    counts = vault.VAULT.counts()
    hubs = vault.VAULT.top_hubs(10)
    mode = "DEMO" if data.is_demo() else "REAL"

    print("J.A.R.V.I.S.")
    print()
    print(f"Mode: {mode}")
    print()
    print(f"Documents: {counts['total']}")
    print(f"Markdown: {counts['markdown']}")
    print(f"Text: {counts['text']}")
    print(f"PDF: {counts['pdf']}")
    print(f"Graph edges: {counts['edges']}")
    print()
    if hubs:
        print("Top hubs:")
        for i, hub in enumerate(hubs, start=1):
            print(f"{i}. {hub['title']} — {hub['links']} links")
    print()
    print(f"MODEL: {'configured' if context.model_configured() else 'OFFLINE (no LLM_API_KEY)'}")
    print(f"VOICE: {'configured' if voice.is_configured() else 'OFFLINE (no ELEVENLABS_API_KEY)'}")
    print(f"Listening on http://{HOST}:{PORT}")
    print()


# ---------------------------------------------------------------------------
# API request handling
# ---------------------------------------------------------------------------

SAFE_STATIC_FILES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/app.js": "app.js",
    "/graph.js": "graph.js",
    "/styles.css": "styles.css",
}

TOOL_HANDLERS = {
    "search_brain": lambda payload: tools.search_brain(payload.get("query", "")),
    "research_web": lambda payload: tools.research_web(payload.get("query", "")),
    "read_inbox": lambda payload: tools.read_inbox(),
    "brief_me": lambda payload: tools.brief_me(),
    "plan_day": lambda payload: tools.plan_day(),
    "remember": lambda payload: tools.remember(payload.get("message", "")),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "JARVIS/1.0"

    def log_message(self, fmt, *args):
        pass  # keep stdout clean; avoid logging content that could include personal data

    # -- helpers ----------------------------------------------------------

    def _send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def _read_raw_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return b""
        return self.rfile.read(length)

    # -- static files -------------------------------------------------------

    def _serve_static(self, url_path: str):
        rel = SAFE_STATIC_FILES.get(url_path)
        if rel is None:
            self._send_json({"error": "not found"}, status=404)
            return
        file_path = (UI_DIR / rel).resolve()
        if UI_DIR.resolve() not in file_path.parents and file_path != UI_DIR.resolve():
            self._send_json({"error": "forbidden"}, status=403)
            return
        if not file_path.exists():
            self._send_json({"error": "not found"}, status=404)
            return
        content_type = {
            ".html": "text/html; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
        }.get(file_path.suffix, "application/octet-stream")
        self._send_bytes(file_path.read_bytes(), content_type)

    # -- routing -----------------------------------------------------------

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in SAFE_STATIC_FILES:
            self._serve_static(path)
            return

        if path == "/api/status":
            self._handle_status()
            return

        if path == "/api/graph":
            self._send_json(vault.VAULT.graph_payload())
            return

        if path == "/api/note":
            qs = urllib.parse.parse_qs(parsed.query)
            doc_id = qs.get("id", [""])[0]
            self._handle_note(doc_id)
            return

        if path == "/api/brief":
            self._handle_tool("brief_me", {})
            return

        if path == "/api/plan":
            self._handle_tool("plan_day", {})
            return

        if path == "/api/inbox":
            self._handle_tool("read_inbox", {})
            return

        if path == "/api/onboarding-status":
            self._send_json({"onboarded": ONBOARDING_FLAG.exists()})
            return

        self._send_json({"error": "not found"}, status=404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/chat":
            payload = self._read_json_body()
            self._handle_chat(payload)
            return

        if path == "/api/listen":
            self._handle_listen()
            return

        if path == "/api/speak":
            payload = self._read_json_body()
            self._handle_speak(payload)
            return

        if path == "/api/remember":
            payload = self._read_json_body()
            self._handle_tool("remember", payload)
            return

        if path == "/api/onboarding-complete":
            self._send_json({"ok": True})
            ONBOARDING_FLAG.parent.mkdir(parents=True, exist_ok=True)
            ONBOARDING_FLAG.write_text("onboarded\n", encoding="utf-8")
            return

        self._send_json({"error": "not found"}, status=404)

    # -- handlers ------------------------------------------------------------

    def _handle_status(self):
        counts = vault.VAULT.counts()
        self._send_json({
            "online": True,
            "model": "online" if context.model_status() == "online" else "offline",
            "voice": "online" if voice.is_configured() else "offline",
            "data_mode": "demo" if data.is_demo() else "real",
            "counts": counts,
            "top_hubs": vault.VAULT.top_hubs(5),
        })

    def _handle_note(self, doc_id: str):
        if not doc_id or not doc_id.isalnum():
            self._send_json({"error": "invalid id"}, status=400)
            return
        node = vault.VAULT.get_node(doc_id)
        if node is None:
            self._send_json({"error": "not found"}, status=404)
            return
        self._send_json({
            "id": doc_id,
            "title": node.title,
            "filename": node.filename,
            "ext": node.ext,
            "content": node.content,
            "extraction_failed": node.extraction_failed,
            "word_count": node.word_count,
            "degree": node.degree,
            "links": [vault.VAULT.nodes[i].title for i in node.link_ids if i in vault.VAULT.nodes],
            "backlinks": [vault.VAULT.nodes[i].title for i in node.backlinks if i in vault.VAULT.nodes],
        })

    def _handle_tool(self, tool_name: str, payload: dict):
        result = TOOL_HANDLERS[tool_name](payload)
        context.HISTORY.add_assistant(result["spoken"], tool=tool_name, card=result["card"])
        self._send_json({"tool": tool_name, **result})

    def _handle_chat(self, payload: dict):
        message = (payload.get("message") or "").strip()
        if not message:
            self._send_json({"error": "empty message"}, status=400)
            return

        context.HISTORY.add_user(message)
        intent = context.classify_intent(message, context.HISTORY)

        if intent in TOOL_HANDLERS:
            result = TOOL_HANDLERS[intent](payload={"query": message, "message": message})
            context.HISTORY.add_assistant(result["spoken"], tool=intent, card=result["card"])
            self._send_json({"tool": intent, **result})
            return

        # plain conversation
        llm_reply = context.call_llm(message, context.HISTORY)
        if llm_reply is not None:
            context.HISTORY.add_assistant(llm_reply, tool=None, card=None)
            self._send_json({"tool": None, "spoken": llm_reply, "card": None, "model": "online"})
        else:
            reply = context.deterministic_reply(message, context.HISTORY)
            context.HISTORY.add_assistant(reply, tool=None, card=None)
            self._send_json({"tool": None, "spoken": reply, "card": None, "model": "offline"})

    def _handle_listen(self):
        content_type = self.headers.get("Content-Type", "audio/webm")
        audio = self._read_raw_body()
        if not audio:
            self._send_json({"ok": False, "text": "", "error": "No audio received."}, status=400)
            return
        result = voice.transcribe(audio, content_type=content_type)
        self._send_json(result)

    def _handle_speak(self, payload: dict):
        text = (payload.get("text") or "").strip()
        result = voice.synthesize(text)
        if not result["ok"]:
            self._send_json({"error": result["error"]}, status=503)
            return
        self._send_bytes(result["audio"], "audio/mpeg")


def _ensure_demo_data() -> None:
    demo_dir = JARVIS_ROOT / "data" / "demo"
    if not data.is_demo():
        return
    if demo_dir.exists() and any(demo_dir.iterdir()):
        return
    sys.path.insert(0, str(JARVIS_ROOT / "data"))
    import generate_demo  # noqa: PLC0415 -- optional, only needed on first run
    generate_demo.main()


def main():
    load_dotenv(JARVIS_ROOT / ".env")
    secure_env_file(JARVIS_ROOT / ".env")

    _ensure_demo_data()
    vault.VAULT.reindex()
    print_startup_banner()

    server = ThreadingHTTPServer((HOST, PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.shutdown()


if __name__ == "__main__":
    main()
