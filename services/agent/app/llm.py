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
    timeout_ms = int(settings.llm_timeout_seconds * 1000)
    return genai.Client(
        api_key=settings.llm_api_key,
        http_options=types.HttpOptions(timeout=timeout_ms),
    )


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


def transcribe(prompt: str, data: bytes, mime: str) -> str:
    return _generate(prompt, data, mime)
