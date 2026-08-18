from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

load_dotenv(Path(__file__).resolve().parents[1].parent / ".env")
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from app.api.debug import router as debug_router
from app.api.dev_web import router as dev_web_router
from app.api.health import router as health_router
from app.api.twilio import router as twilio_router
from app.config import get_settings
from app.monitoring.logging import log_event, setup_logging
from app.pipeline.media_loop import warmup_greeting

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging()
    get_settings().grievance_dir()
    get_settings().call_log_dir_path()
    try:
        await warmup_greeting()
    except Exception as exc:
        log_event("TTS", "greeting_warmup_skipped", error=str(exc)[:200])
    log_event("CALL", "service_ready")
    yield


app = FastAPI(
    title="Uttarakhand Cyber-Fraud Grievance Voice Agent",
    version="0.3.0",
    description="POC intake agent. Not the official 1930 / NCRP service.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
app.include_router(health_router)
app.include_router(debug_router)
app.include_router(dev_web_router)
app.include_router(twilio_router)


@app.get("/")
async def root():
    return FileResponse(STATIC_DIR / "chat.html")


@app.get("/api")
async def api_info():
    return {
        "service": "uttarakhand-voice-grievance",
        "health": "/health",
        "chat": "/",
        "chat_api": "POST /api/dev/chat",
        "twilio_voice": "POST /api/twilio/incoming",
        "media": "WS /api/twilio/media-stream",
        "not_official_1930": True,
    }
