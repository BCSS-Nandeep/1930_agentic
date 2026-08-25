from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from app.agent.safety import mask_secrets
from app.config import get_settings

log = logging.getLogger("cyb.voice")


def setup_logging() -> None:
    level = getattr(logging, get_settings().log_level.upper(), logging.INFO)
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s %(message)s")


_SENSITIVE_TEXT_KEYS = ("text", "transcript", "content", "reply", "user_text")


def log_event(component: str, event: str, **fields: Any) -> None:
    """Structured log helper. Always masks OTP/PIN/CVV/card patterns in text fields.

    When ``debug_transcripts`` is False (default), transcript bodies are truncated
    or replaced so PII is not dumped into logs by accident.
    """
    settings = get_settings()
    payload: dict[str, Any] = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
    for key in _SENSITIVE_TEXT_KEYS:
        if key not in payload or payload[key] is None:
            continue
        raw = str(payload[key])
        masked = mask_secrets(raw)
        if settings.debug_transcripts:
            payload[key] = masked
        elif key == "transcript":
            payload[key] = "[redacted]"
        else:
            payload[key] = masked[:80]
    log.info("[%s] %s %s", component, event, json.dumps(payload, ensure_ascii=False, default=str))
