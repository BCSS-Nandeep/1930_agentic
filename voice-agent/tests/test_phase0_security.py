"""Phase 0 security: log redaction and debug endpoint gates."""

from __future__ import annotations

import logging
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.debug import router as debug_router
from app.api.dev_web import router as dev_web_router
from app.config import get_settings
from app.conversation.session import SESSIONS
from app.monitoring.logging import log_event


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_log_event_always_masks_otp_even_when_debug_transcripts_on(caplog):
    with patch.dict("os.environ", {"DEBUG_TRANSCRIPTS": "true"}, clear=False):
        get_settings.cache_clear()
        with caplog.at_level(logging.INFO, logger="cyb.voice"):
            log_event("STT", "transcript_ready", text="mera otp 123456 hai")
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "123456" not in joined
    assert "[REDACTED]" in joined


def test_log_event_redacts_transcript_when_debug_transcripts_off(caplog):
    with patch.dict("os.environ", {"DEBUG_TRANSCRIPTS": "false"}, clear=False):
        get_settings.cache_clear()
        with caplog.at_level(logging.INFO, logger="cyb.voice"):
            log_event("STT", "transcript_ready", transcript="full grievance story with upi")
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "[redacted]" in joined
    assert "full grievance story" not in joined


def test_debug_session_404_when_debug_false():
    app = FastAPI()
    app.include_router(debug_router)
    with patch.dict("os.environ", {"DEBUG": "false", "APP_ENV": "development"}, clear=False):
        get_settings.cache_clear()
        client = TestClient(app)
        r = client.get("/debug/session/does-not-exist")
        assert r.status_code == 404


def test_debug_session_hard_blocked_in_production_even_if_debug_true():
    app = FastAPI()
    app.include_router(debug_router)
    state = SESSIONS.create(caller_phone="9999999999")
    call_id = str(state.call_id)
    with patch.dict("os.environ", {"DEBUG": "true", "APP_ENV": "production"}, clear=False):
        get_settings.cache_clear()
        client = TestClient(app)
        r = client.get(f"/debug/session/{call_id}")
        assert r.status_code == 404
    SESSIONS.drop(call_id)


def test_production_requires_chat_token_configured():
    app = FastAPI()
    app.include_router(dev_web_router)
    with patch.dict(
        "os.environ",
        {"APP_ENV": "production", "CHAT_API_TOKEN": "", "DEBUG": "false"},
        clear=False,
    ):
        get_settings.cache_clear()
        client = TestClient(app)
        r = client.post("/api/dev/chat", json={"text": ""})
        assert r.status_code == 503


def test_production_rejects_missing_bearer():
    app = FastAPI()
    app.include_router(dev_web_router)
    with patch.dict(
        "os.environ",
        {"APP_ENV": "production", "CHAT_API_TOKEN": "secret-test-token", "DEBUG": "false"},
        clear=False,
    ):
        get_settings.cache_clear()
        client = TestClient(app)
        r = client.post("/api/dev/chat", json={"text": ""})
        assert r.status_code == 401


def test_production_accepts_valid_bearer():
    app = FastAPI()
    app.include_router(dev_web_router)
    with patch.dict(
        "os.environ",
        {"APP_ENV": "production", "CHAT_API_TOKEN": "secret-test-token", "DEBUG": "false"},
        clear=False,
    ):
        get_settings.cache_clear()
        client = TestClient(app)
        r = client.post(
            "/api/dev/chat",
            json={"text": ""},
            headers={"Authorization": "Bearer secret-test-token"},
        )
        assert r.status_code == 200
        assert r.json().get("session_id")
        SESSIONS.drop(r.json()["session_id"])
