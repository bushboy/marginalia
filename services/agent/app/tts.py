"""Speech for a prep script. Returns MP3, using the key the app already has."""

import re
import subprocess

import httpx
from google import genai
from google.genai import errors, types

from app.settings import settings

_UNSET = {"", "replace-me", "unset"}


class SpeechError(Exception):
    pass


def speech_configured() -> bool:
    provider = settings.tts_provider.strip().lower()
    model = settings.tts_model.strip().lower()
    voice = settings.tts_voice.strip()
    key = settings.llm_api_key.strip()
    if provider in _UNSET or model in _UNSET or voice in _UNSET or key in _UNSET:
        return False
    return provider in {"gemini", "openai"} and settings.llm_provider.strip().lower() == provider


def synthesize(text: str, voice: str | None = None) -> bytes:
    chosen = (voice or settings.tts_voice).strip()
    provider = settings.tts_provider.strip().lower()
    if provider == "openai":
        return _openai(text, chosen)
    return _gemini(text, chosen)


def mp3_seconds(data: bytes, words: int) -> int:
    parsed = _ffmpeg_duration(data)
    if parsed is not None:
        return max(1, parsed)
    return max(1, round(words / 150 * 60))


def _gemini(text: str, voice: str) -> bytes:
    client = genai.Client(
        api_key=settings.llm_api_key,
        http_options=types.HttpOptions(
            api_version="v1beta",
            timeout=int(max(settings.llm_timeout_seconds, 60) * 1000),
        ),
    )
    config = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
            )
        ),
    )
    last: Exception | None = None
    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model=settings.tts_model,
                contents=text,
                config=config,
            )
            return _to_mp3(_audio_bytes(response))
        except SpeechError:
            raise
        except Exception as exc:
            last = exc
            if attempt == 0 and _retriable(exc):
                continue
            raise SpeechError("The speech service could not read the brief.") from exc
    raise SpeechError("The speech service could not read the brief.") from last


def _openai(text: str, voice: str) -> bytes:
    try:
        response = httpx.post(
            "https://api.openai.com/v1/audio/speech",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json={
                "model": settings.tts_model,
                "voice": voice,
                "input": text,
                "response_format": "mp3",
            },
            timeout=max(settings.llm_timeout_seconds, 60),
        )
    except httpx.HTTPError as exc:
        raise SpeechError("The speech service could not read the brief.") from exc
    if response.status_code >= 400 or not response.content:
        raise SpeechError("The speech service could not read the brief.")
    return response.content


def _audio_bytes(response) -> tuple[bytes, str]:
    chunks: list[bytes] = []
    mime = ""
    for candidate in getattr(response, "candidates", None) or []:
        content = getattr(candidate, "content", None)
        for part in getattr(content, "parts", None) or []:
            blob = getattr(part, "inline_data", None)
            data = getattr(blob, "data", None) if blob else None
            if data:
                chunks.append(data)
                mime = getattr(blob, "mime_type", None) or mime
    if not chunks:
        raise SpeechError("The speech service returned no audio.")
    return b"".join(chunks), mime


def _to_mp3(audio: tuple[bytes, str]) -> bytes:
    raw, mime = audio
    lowered = mime.lower()
    if "mpeg" in lowered or "mp3" in lowered or raw.startswith(b"ID3") or raw[:2] == b"\xff\xfb":
        return raw
    rate = 24000
    for piece in lowered.split(";"):
        piece = piece.strip()
        if piece.startswith("rate="):
            try:
                rate = int(piece.split("=", 1)[1])
            except ValueError:
                rate = 24000
    if raw.startswith(b"RIFF") or "wav" in lowered:
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-f", "mp3", "pipe:1"]
    else:
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "s16le",
            "-ar",
            str(rate),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-f",
            "mp3",
            "pipe:1",
        ]
    try:
        proc = subprocess.run(command, input=raw, capture_output=True, check=False)
    except OSError as exc:
        raise SpeechError("The speech service could not read the brief.") from exc
    if proc.returncode != 0 or not proc.stdout:
        raise SpeechError("The speech service could not read the brief.")
    return proc.stdout


def _ffmpeg_duration(data: bytes) -> int | None:
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", "pipe:0", "-f", "null", "-"],
            input=data,
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    match = re.search(br"Duration:\s+(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not match:
        return None
    hours = int(match.group(1))
    minutes = int(match.group(2))
    seconds = float(match.group(3))
    return int(round(hours * 3600 + minutes * 60 + seconds))


def _retriable(exc: Exception) -> bool:
    if isinstance(exc, errors.ServerError):
        return True
    return isinstance(exc, (httpx.TimeoutException, httpx.TransportError, TimeoutError, ConnectionError, OSError))
