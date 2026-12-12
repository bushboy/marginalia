import asyncio
import time
from contextlib import contextmanager
from typing import Annotated

import psycopg
from fastapi import APIRouter, Cookie
from fastapi.responses import JSONResponse, Response

from app import audio_cache, tts
from app.cookies import attach_session
from app.runs import Run, StepRecord
from app.settings import settings
from app.store import claim_model_call, open_session, record_run
from app.tools.brief_script import build_script, word_count

router = APIRouter()


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    body = {"error": {"code": code, "message": message}}
    body.update(extra)
    return JSONResponse(status_code=status, content=body)


def _spoken(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes, rest = divmod(seconds, 60)
    return f"{minutes} min {rest} s"


class _Recorder:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.steps: list[dict] = []
        self.run = Run(session_id, "audio") if settings.feature_live_activity else None
        self.started = time.perf_counter()

    @contextmanager
    def step(self, tool: str, summary: str, done: str | None = None):
        if self.run is not None:
            with self.run.step(tool, summary, done=done) as handle:
                yield handle
            return
        handle = StepRecord()
        started = time.perf_counter()
        try:
            yield handle
        finally:
            final = handle.summary or done or summary
            self.steps.append(
                {
                    "tool": tool,
                    "summary": final,
                    "status": handle.status,
                    "ms": max(0, int((time.perf_counter() - started) * 1000)),
                }
            )

    def finish(self, status: str, error: str | None = None) -> str:
        if self.run is not None:
            return self.run.finish(status, error=error)
        duration = max(0, int((time.perf_counter() - self.started) * 1000))
        return record_run(self.session_id, "audio", status, self.steps, duration, error)


def _load(session_id: str, brief_id: str) -> dict | None:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            """
            select b.body, a.session_number, a.starts_at, c.alias, c.goals
            from prep_briefs b
            join appointments a on a.id = b.appointment_id
            join clients c on c.id = a.client_id
            where b.id = %s and b.demo_session_id = %s
            """,
            (brief_id, session_id),
        ).fetchone()
    if row is None:
        return None
    return {
        "brief": row[0],
        "session_number": row[1],
        "starts_at": row[2],
        "alias": row[3],
        "goals": row[4],
    }


@router.post("/api/prep-briefs/{brief_id}/audio")
async def create_brief_audio(
    brief_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> JSONResponse:
    if not settings.feature_audio_brief:
        return _error(404, "not_found", "Audio is not available.")
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    found = await asyncio.to_thread(_load, session_id, brief_id)
    if found is None:
        return attach_session(
            _error(404, "not_found", "That brief is not in this practice."),
            session_id,
        )
    cached = audio_cache.get(brief_id)
    script = build_script(
        found["brief"],
        alias=found["alias"],
        session_number=found["session_number"],
        starts_at=found["starts_at"],
        goals=found["goals"],
    )
    if cached is not None:
        return attach_session(
            JSONResponse(
                {
                    "script": script,
                    "audio_url": f"/api/prep-briefs/{brief_id}/audio.mp3",
                }
            ),
            session_id,
        )

    recorder = _Recorder(session_id)
    count = word_count(script)
    with recorder.step(
        "brief_script",
        "Building the spoken script…",
        done=f"Built a {count}-word script from the validated brief",
    ):
        pass
    audio_url = None
    status = "ok"
    error = None
    try:
        if tts.speech_configured():
            if not await asyncio.to_thread(claim_model_call, session_id):
                with recorder.step("synthesize_speech", "Model call limit reached."):
                    pass
                run_id = recorder.finish("rate_limited", error="This demo session has used its model calls.")
                return attach_session(
                    _error(
                        429,
                        "rate_limited",
                        "This demo session has used its model calls. Start a fresh browser window to continue.",
                        run_id=run_id,
                    ),
                    session_id,
                )
            with recorder.step("synthesize_speech", "Generating audio…") as current:
                try:
                    audio = await asyncio.to_thread(tts.synthesize, script, settings.tts_voice)
                except tts.SpeechError as exc:
                    current.summary = "The speech service was unavailable."
                    status = "fallback"
                    error = str(exc)
                else:
                    audio_cache.put(brief_id, audio)
                    seconds = await asyncio.to_thread(tts.mp3_seconds, audio, count)
                    current.summary = f"Generated audio ({_spoken(seconds)})"
                    audio_url = f"/api/prep-briefs/{brief_id}/audio.mp3"
        else:
            with recorder.step(
                "synthesize_speech",
                "Generating audio…",
                done="The speech service was unavailable.",
            ):
                status = "fallback"
    except Exception as exc:
        recorder.finish("error", error=str(exc))
        raise
    recorder.finish(status, error=error)
    return attach_session(
        JSONResponse({"script": script, "audio_url": audio_url}),
        session_id,
    )


@router.get("/api/prep-briefs/{brief_id}/audio.mp3")
async def read_brief_audio(
    brief_id: str,
    mg_session: Annotated[str | None, Cookie()] = None,
) -> Response:
    if not settings.feature_audio_brief:
        return _error(404, "not_found", "Audio is not available.")
    session_id, _seeded = await asyncio.to_thread(open_session, mg_session)
    if await asyncio.to_thread(_load, session_id, brief_id) is None:
        return attach_session(
            _error(404, "not_found", "That brief is not in this practice."),
            session_id,
        )
    audio = audio_cache.get(brief_id)
    if audio is None:
        return attach_session(
            _error(404, "not_ready", "The audio is not ready. Ask for it again."),
            session_id,
        )
    response = Response(content=audio, media_type="audio/mpeg")
    return attach_session(response, session_id)
