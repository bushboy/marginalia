import json

import httpx
from google import genai
from google.genai import errors, types

from app.settings import settings

try:
    import httpx2
except ImportError:  # pragma: no cover - the SDK currently depends on httpx2
    httpx2 = None


class ModelError(Exception):
    pass


_UNSET = {"", "replace-me", "unset"}


def model_configured() -> bool:
    key = settings.llm_api_key.strip()
    model = settings.llm_model.strip()
    return key not in _UNSET and model not in _UNSET


def _client() -> genai.Client:
    # The configured timeout is the spec's 45s. gemini-3.8-flash still spends
    # about that long thinking on a short JSON call, and the value is sent as
    # the server deadline, so a draft dies with 504. Give the server two minutes.
    seconds = max(settings.llm_timeout_seconds, 120)
    return genai.Client(
        api_key=settings.llm_api_key,
        http_options=types.HttpOptions(timeout=int(seconds * 1000)),
    )


def _thinking() -> types.ThinkingConfig:
    return types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)


def _retriable(exc: Exception) -> bool:
    if isinstance(exc, errors.ServerError):
        return True
    network = (httpx.TimeoutException, httpx.TransportError, TimeoutError, ConnectionError, OSError)
    if httpx2 is not None:
        network = network + (httpx2.TimeoutException, httpx2.TransportError)
    return isinstance(exc, network)


def _generate(prompt: str, data: bytes, mime: str) -> str:
    client = _client()
    last: Exception | None = None
    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model=settings.llm_model,
                contents=[
                    types.Part.from_bytes(data=data, mime_type=mime),
                    prompt,
                ],
                config=types.GenerateContentConfig(thinking_config=_thinking()),
            )
            text = (getattr(response, "text", None) or "").strip()
            if not text:
                raise ModelError("The model returned an empty reading.")
            return text
        except ModelError:
            raise
        except Exception as exc:
            last = exc
            if attempt == 0 and _retriable(exc):
                continue
            if isinstance(exc, errors.ServerError) or _retriable(exc):
                raise ModelError("The model call failed. Try again in a moment.") from exc
            raise ModelError("The model could not read that file.") from exc
    raise ModelError("The model call failed.") from last


def extract_text(prompt: str, data: bytes, mime: str) -> str:
    return _generate(prompt, data, mime)


def generate_json(prompt: str, payload: dict, schema: dict) -> dict:
    """One structured draft. Retries once on a network error or HTTP 5xx."""
    if not model_configured():
        raise ModelError("Add a Gemini key to draft a note.")
    client = _client()
    contents = f"{prompt}\n\nINPUT\n{json.dumps(payload, ensure_ascii=False)}"
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema,
        thinking_config=_thinking(),
    )
    last: Exception | None = None
    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model=settings.llm_model,
                contents=contents,
                config=config,
            )
            text = (getattr(response, "text", None) or "").strip()
            if not text:
                raise ModelError("The model returned an empty draft.")
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ModelError("The model returned a draft that could not be read.") from exc
            if not isinstance(parsed, dict):
                raise ModelError("The model returned a draft that could not be read.")
            return parsed
        except ModelError:
            raise
        except Exception as exc:
            if isinstance(exc, errors.APIError) and exc.code == 429:
                raise ModelError("The model quota for this key is used up. Try again later.") from exc
            last = exc
            if attempt == 0 and _retriable(exc):
                continue
            raise ModelError("The model could not draft the note.") from exc
    raise ModelError("The model could not draft the note.") from last


def transcribe(prompt: str, data: bytes, mime: str) -> str:
    return _generate(prompt, data, mime)
