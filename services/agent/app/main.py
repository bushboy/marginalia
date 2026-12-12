import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.audio import router as audio_router
from app.capture import router as capture_router
from app.handoffs import router as handoff_router
from app.live import bind_loop
from app.migrate import apply_migrations
from app.notes import router as notes_router
from app.practice import router as practice_router
from app.prep import router as prep_router
from app.settings import feature_flags, settings


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await asyncio.to_thread(apply_migrations, settings.database_url)
    bind_loop(asyncio.get_running_loop())
    yield
    bind_loop(None)


app = FastAPI(title="Marginalia agent", lifespan=lifespan)
app.include_router(capture_router)
app.include_router(practice_router)
app.include_router(notes_router)
app.include_router(prep_router)
app.include_router(audio_router)
app.include_router(handoff_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.cors_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health() -> dict:
    return {"ok": True, "model": settings.llm_model}


@app.get("/api/config")
async def config() -> dict:
    return {"features": feature_flags()}
