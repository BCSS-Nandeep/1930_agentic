import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.agent import router as agent_router
from app.api.auth import router as auth_router
from app.api.cases import router as cases_router
from app.api.integrations import router as integrations_router
from app.auth.seed import seed_users
from app.config import get_settings
from app.database.session import SessionLocal, engine
from app.models.orm import Base
from app.observability import RateLimit, RequestContext

settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))


@asynccontextmanager
async def lifespan(_: FastAPI):
    Path(settings.resolved_storage_dir).mkdir(parents=True, exist_ok=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal() as db:
        await seed_users(db)
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    description="POC cyber-fraud grievance API. Not the official 1930 service.",
    lifespan=lifespan,
)
app.add_middleware(RequestContext)
app.add_middleware(RateLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Service-Token", "X-Request-Id"],
)

app.include_router(auth_router)
app.include_router(cases_router)
app.include_router(agent_router)
app.include_router(integrations_router)


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    if isinstance(exc, (StarletteHTTPException, HTTPException, RequestValidationError)):
        raise exc
    if settings.app_env == "development":
        return JSONResponse(status_code=500, content={"detail": str(exc)})
    return JSONResponse(status_code=500, content={"detail": "Internal error"})


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "env": settings.app_env,
        "auth_mode": settings.auth_mode,
        "llm_configured": settings.llm_configured,
        "llm_model": settings.resolved_llm_model,
        "database": "sqlite" if settings.resolved_database_url.startswith("sqlite") else "postgres",
        "s3_configured": bool(settings.s3_endpoint),
        "keycloak_configured": bool(settings.keycloak_url),
        "livekit_url": settings.livekit_url,
        "livekit_configured": bool(settings.livekit_url),
        "notice": "This POC is not the official 1930 service.",
    }


@app.get("/api/meta")
async def meta():
    s = get_settings()
    return {
        "product": s.app_name,
        "not_official_1930": True,
        "auth_mode": s.auth_mode,
        "llm_provider": s.llm_provider,
        "llm_configured": s.llm_configured,
        "llm_model": s.resolved_llm_model,
        "asr_provider": s.asr_provider,
        "tts_provider": s.tts_provider,
        "database": "sqlite" if s.resolved_database_url.startswith("sqlite") else "postgres",
        "livekit_url": s.livekit_url,
        "missing_external": [
            name
            for name, ok in {
                "OLLAMA_HOST": s.llm_configured,
                "LIVEKIT_RUNNING": bool(s.livekit_url),
                "KEYCLOAK_URL": bool(s.keycloak_url),
                "S3_ENDPOINT": bool(s.s3_endpoint),
            }.items()
            if not ok
        ],
    }
