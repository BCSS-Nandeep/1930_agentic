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


def log_event(component: str, event: str, **fields: Any) -> None:
    payload = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
    if not get_settings().debug_transcripts:
        if "text" in payload:
            payload["text"] = mask_secrets(str(payload["text"]))[:80]
        if "transcript" in payload:
            payload["transcript"] = "[redacted]"
    log.info("[%s] %s %s", component, event, json.dumps(payload, ensure_ascii=False, default=str))
