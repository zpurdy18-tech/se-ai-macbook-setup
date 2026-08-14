"""
ElevenLabs voice integration. The API key lives only in this process
(read from the environment) and is never sent to the browser.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid

STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"
TTS_URL_TEMPLATE = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
DEFAULT_VOICE_ID = "21m00Tcm4TlvDq8ikWAM"  # ElevenLabs default demo voice
STT_MODEL = "scribe_v1"


def is_configured() -> bool:
    return bool(os.environ.get("ELEVENLABS_API_KEY"))


def transcribe(audio_bytes: bytes, content_type: str = "audio/webm") -> dict:
    """POST audio to ElevenLabs Scribe. Returns {"ok": bool, "text": str, "error": str}."""
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        return {"ok": False, "text": "", "error": "Voice service unavailable."}

    boundary = uuid.uuid4().hex
    body = _build_multipart(boundary, audio_bytes, content_type)

    req = urllib.request.Request(
        STT_URL,
        data=body,
        method="POST",
        headers={
            "xi-api-key": api_key,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        text = payload.get("text", "")
        return {"ok": True, "text": text, "error": ""}
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError):
        return {"ok": False, "text": "", "error": "Transcription unavailable."}


def _build_multipart(boundary: str, audio_bytes: bytes, content_type: str) -> bytes:
    parts = []
    parts.append(f"--{boundary}\r\n".encode())
    parts.append(b'Content-Disposition: form-data; name="model_id"\r\n\r\n')
    parts.append(STT_MODEL.encode() + b"\r\n")
    parts.append(f"--{boundary}\r\n".encode())
    parts.append(
        f'Content-Disposition: form-data; name="file"; filename="audio.webm"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode()
    )
    parts.append(audio_bytes)
    parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts)


def synthesize(text: str, voice_id: str | None = None) -> dict:
    """POST text to ElevenLabs TTS. Returns {"ok": bool, "audio": bytes, "error": str}."""
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        return {"ok": False, "audio": b"", "error": "Voice service unavailable."}
    if not text.strip():
        return {"ok": False, "audio": b"", "error": "Nothing to speak."}

    url = TTS_URL_TEMPLATE.format(voice_id=voice_id or DEFAULT_VOICE_ID)
    payload = json.dumps({
        "text": text,
        "model_id": "eleven_turbo_v2",
        "voice_settings": {"stability": 0.4, "similarity_boost": 0.8},
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            audio = resp.read()
        return {"ok": True, "audio": audio, "error": ""}
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        return {"ok": False, "audio": b"", "error": "Voice service unavailable."}
