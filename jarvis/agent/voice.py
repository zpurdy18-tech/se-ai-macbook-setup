"""
ElevenLabs speech in and out. Holds the API key — it must never reach the
browser. The page posts text/audio to the server; this module talks to
ElevenLabs and returns bytes or text.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid

TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"
DEFAULT_VOICE_ID = "21m00Tcm4TlvDq8ikWAM"  # ElevenLabs stock voice ("Rachel")
DEFAULT_STT_MODEL = "scribe_v1"
TIMEOUT_SECONDS = 30


class VoiceError(RuntimeError):
    """Raised whenever voice in/out can't happen. Callers must surface this
    on screen — a silent failure here is the worst failure in the app."""


def _api_key() -> str:
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise VoiceError("no ELEVENLABS_API_KEY configured")
    return key


def available() -> bool:
    return bool(os.environ.get("ELEVENLABS_API_KEY", "").strip())


def text_to_speech(text: str) -> bytes:
    if not text.strip():
        raise VoiceError("nothing to speak")
    key = _api_key()
    voice_id = os.environ.get("ELEVENLABS_VOICE_ID", DEFAULT_VOICE_ID)
    payload = json.dumps({
        "text": text,
        "model_id": os.environ.get("ELEVENLABS_TTS_MODEL", "eleven_turbo_v2_5"),
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
    }).encode("utf-8")
    req = urllib.request.Request(
        TTS_URL.format(voice_id=voice_id),
        data=payload,
        method="POST",
        headers={
            "xi-api-key": key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        raise VoiceError(f"ElevenLabs text-to-speech failed ({e.code}): {detail}") from e
    except urllib.error.URLError as e:
        raise VoiceError(f"ElevenLabs unreachable: {e.reason}") from e


def _multipart_body(fields: dict[str, str], file_field: str, filename: str,
                     content_type: str, file_bytes: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    parts.append(
        (f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
         f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n').encode()
        + file_bytes + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), boundary


def speech_to_text(audio_bytes: bytes, content_type: str = "audio/webm") -> str:
    if not audio_bytes:
        raise VoiceError("no audio captured")
    key = _api_key()
    model_id = os.environ.get("ELEVENLABS_STT_MODEL", DEFAULT_STT_MODEL)
    body, boundary = _multipart_body(
        {"model_id": model_id}, "file", "audio.webm", content_type, audio_bytes,
    )
    req = urllib.request.Request(
        STT_URL,
        data=body,
        method="POST",
        headers={
            "xi-api-key": key,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        raise VoiceError(f"ElevenLabs speech-to-text failed ({e.code}): {detail}") from e
    except urllib.error.URLError as e:
        raise VoiceError(f"ElevenLabs unreachable: {e.reason}") from e
    text = data.get("text", "")
    if not text:
        raise VoiceError("heard nothing intelligible")
    return text
