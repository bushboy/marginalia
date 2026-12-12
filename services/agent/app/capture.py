import time
from pathlib import Path

from fastapi import APIRouter, Cookie, UploadFile
from fastapi.responses import JSONResponse

from app import fallbacks, llm
from app.cookies import attach_session
from app.runs import Run
from app.settings import settings
from app.store import claim_model_call, ensure_session, record_run

router = APIRouter()

MAX_BYTES = 10 * 1024 * 1024
PROMPTS = Path(__file__).resolve().parent / "prompts"

IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".heic": "image/heic",
    ".heif": "image/heif",
}
AUDIO_TYPES = {
    ".webm": "audio/webm",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".ogg": "audio/ogg",
}


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _mime(upload: UploadFile, allowed: dict[str, str]) -> str | None:
    name = (upload.filename or "").lower()
    suffix = Path(name).suffix
    if suffix in allowed:
        return allowed[suffix]
    content_type = (upload.content_type or "").split(";")[0].strip().lower()
    for mime in allowed.values():
        if content_type == mime:
            return mime
    if content_type == "image/jpg" and "image/jpeg" in allowed.values():
        return "image/jpeg"
    return None


async def _read_limited(upload: UploadFile) -> bytes | None:
    chunks: list[bytes] = []
    total = 0
    while True:
        block = await upload.read(1024 * 1024)
        if not block:
            break
        total += len(block)
        if total > MAX_BYTES:
            return None
        chunks.append(block)
    return b"".join(chunks)


def _with_session(session_id: str, content: dict, status: int = 200) -> JSONResponse:
    return attach_session(JSONResponse(status_code=status, content=content), session_id)


LIVE_COPY = {
    "extract_written_note": ("Reading handwriting…", "Read the handwritten note."),
    "transcribe_dictation": ("Transcribing dictation…", "Transcribed the voice recap."),
}


def _run_live(
    cookie: str | None,
    kind: str,
    tool: str,
    summary: str,
    data: bytes,
    mime: str,
    result_key: str,
    prompt_name: str,
    reader,
) -> JSONResponse:
    session_id = ensure_session(cookie)
    saved = fallbacks.lookup(data)
    running, done = LIVE_COPY.get(tool, (summary, summary))
    run = Run(session_id, kind)

    def respond(status: str, payload: dict | None, error: str | None, http_status: int = 200) -> JSONResponse:
        run_id = run.finish(
            status,
            error=error,
            dropped_items=0,
        )
        if payload is None:
            body = {
                "error": {
                    "code": "rate_limited" if status == "rate_limited" else (
                        "model_unconfigured" if error == "Model is not configured." else "model_unavailable"
                    ),
                    "message": {
                        "rate_limited": "This demo session has used its model calls. Start a fresh browser window to continue.",
                        "model_unconfigured": "Add a Gemini key to read a new file. The samples still run without one.",
                    }.get(
                        "rate_limited" if status == "rate_limited" else (
                            "model_unconfigured" if error == "Model is not configured." else "model_unavailable"
                        ),
                        "The model could not read that file. Try the sample, or type the text instead.",
                    ),
                },
                "run_id": run_id,
            }
            return _with_session(session_id, body, status=http_status)
        body = {"run_id": run_id, "from_fallback": status == "fallback", **payload}
        return _with_session(session_id, body)

    try:
        if llm.model_configured():
            if not claim_model_call(session_id):
                with run.step(tool, "Model call limit reached."):
                    pass
                return respond("rate_limited", None, "This demo session has used its model calls.", 429)
            outcome: tuple[str, dict | None, str | None] = ("error", None, None)
            with run.step(tool, running, done=done) as current:
                try:
                    text = reader((PROMPTS / prompt_name).read_text(encoding="utf-8"), data, mime)
                except llm.ModelError as exc:
                    if saved and result_key in saved:
                        current.summary = done
                        outcome = ("fallback", {result_key: saved[result_key]}, str(exc))
                    else:
                        current.summary = "The model call failed."
                        current.status = "error"
                        outcome = ("error", None, str(exc))
                else:
                    outcome = ("ok", {result_key: text}, None)
            status, payload, error = outcome
            if status == "error":
                return respond("error", None, error, 503)
            return respond(status, payload, error)
        with run.step(tool, running, done=done) as current:
            if saved and result_key in saved:
                outcome = ("fallback", {result_key: saved[result_key]}, None)
            else:
                current.summary = "No model is configured."
                current.status = "error"
                outcome = ("error", None, "Model is not configured.")
        status, payload, error = outcome
        if status == "error":
            return respond("error", None, error, 503)
        return respond(status, payload, error)
    except Exception as exc:
        run.finish("error", error=str(exc))
        raise


def _run(
    cookie: str | None,
    kind: str,
    tool: str,
    summary: str,
    data: bytes,
    mime: str,
    result_key: str,
    prompt_name: str,
    reader,
) -> JSONResponse:
    if settings.feature_live_activity:
        return _run_live(
            cookie,
            kind,
            tool,
            summary,
            data,
            mime,
            result_key,
            prompt_name,
            reader,
        )
    started = time.perf_counter()
    session_id = ensure_session(cookie)
    saved = fallbacks.lookup(data)

    def finish(status: str, payload: dict, error: str | None, ms: int) -> JSONResponse:
        run_id = record_run(
            session_id,
            kind,
            status,
            [{"tool": tool, "summary": summary, "ms": ms}],
            ms,
            error,
        )
        body = {"run_id": run_id, "from_fallback": status == "fallback", **payload}
        return _with_session(session_id, body)

    if llm.model_configured():
        if not claim_model_call(session_id):
            ms = int((time.perf_counter() - started) * 1000)
            run_id = record_run(
                session_id,
                kind,
                "rate_limited",
                [{"tool": tool, "summary": "Model call limit reached.", "ms": ms}],
                ms,
                "This demo session has used its model calls.",
            )
            return _with_session(
                session_id,
                {
                    "error": {
                        "code": "rate_limited",
                        "message": "This demo session has used its model calls. Start a fresh browser window to continue.",
                    },
                    "run_id": run_id,
                },
                status=429,
            )
        try:
            text = reader((PROMPTS / prompt_name).read_text(encoding="utf-8"), data, mime)
        except llm.ModelError as exc:
            ms = int((time.perf_counter() - started) * 1000)
            if saved and result_key in saved:
                return finish("fallback", {result_key: saved[result_key]}, str(exc), ms)
            run_id = record_run(
                session_id,
                kind,
                "error",
                [{"tool": tool, "summary": "The model call failed.", "ms": ms}],
                ms,
                str(exc),
            )
            return _with_session(
                session_id,
                {
                    "error": {
                        "code": "model_unavailable",
                        "message": "The model could not read that file. Try the sample, or type the text instead.",
                    },
                    "run_id": run_id,
                },
                status=503,
            )
        ms = int((time.perf_counter() - started) * 1000)
        return finish("ok", {result_key: text}, None, ms)

    ms = int((time.perf_counter() - started) * 1000)
    if saved and result_key in saved:
        return finish("fallback", {result_key: saved[result_key]}, None, ms)
    run_id = record_run(
        session_id,
        kind,
        "error",
        [{"tool": tool, "summary": "No model is configured.", "ms": ms}],
        ms,
        "Model is not configured.",
    )
    return _with_session(
        session_id,
        {
            "error": {
                "code": "model_unconfigured",
                "message": "Add a Gemini key to read a new file. The samples still run without one.",
            },
            "run_id": run_id,
        },
        status=503,
    )


@router.post("/api/capture/extract")
async def extract_note(
    image: UploadFile,
    mg_session: str | None = Cookie(default=None),
):
    mime = _mime(image, IMAGE_TYPES)
    if mime is None:
        return _error(
            400,
            "unsupported_type",
            "Upload a JPG, PNG, or HEIC photo of the notes.",
        )
    data = await _read_limited(image)
    if data is None:
        return _error(400, "file_too_large", "That file is over 10 MB. Use a smaller photo.")
    if not data:
        return _error(400, "empty_file", "That file is empty.")
    return _run(
        mg_session,
        "extract",
        "extract_written_note",
        "Read the handwritten note.",
        data,
        mime,
        "text",
        "extract_written_note.txt",
        llm.extract_text,
    )


@router.post("/api/capture/transcribe")
async def transcribe_recap(
    audio: UploadFile,
    mg_session: str | None = Cookie(default=None),
):
    mime = _mime(audio, AUDIO_TYPES)
    if mime is None:
        return _error(
            400,
            "unsupported_type",
            "Upload a WEBM, WAV, MP3, M4A, or OGG voice file.",
        )
    data = await _read_limited(audio)
    if data is None:
        return _error(400, "file_too_large", "That file is over 10 MB. Use a shorter recording.")
    if not data:
        return _error(400, "empty_file", "That file is empty.")
    return _run(
        mg_session,
        "transcribe",
        "transcribe_dictation",
        "Transcribed the voice recap.",
        data,
        mime,
        "transcript",
        "transcribe_dictation.txt",
        llm.transcribe,
    )
