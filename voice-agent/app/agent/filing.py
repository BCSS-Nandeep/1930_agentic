"""Idempotent grievance filing — JSON persistence (not Prisma/Postgres).

Hybrid B: only the confirmation/file graph node may call this. LLM never files.
"""

from __future__ import annotations

import json
from typing import Any

from app.agent.schema import CompletionStatus, Grievance
from app.config import get_settings
from app.llm.prompts import CLOSING_HI
from app.monitoring.logging import log_event

# In-process duplicate guard (same call_id cannot create a second ticket).
_FILED_CALL_IDS: set[str] = set()


def assign_ticket_id(call_id: Any) -> str:
    return f"1930-{str(call_id).replace('-', '')[:8].upper()}"


def closing_with_ticket(ticket_id: str, language: str = "hi") -> str:
    """Dynamic confirmation — ticket ID is never hardcoded."""
    tid = (ticket_id or "").strip() or "pending"
    if (language or "hi").startswith("en"):
        return (
            "I have prepared your grievance details. "
            "This is not an official 1930 or NCRP registration. "
            f"Your ticket ID is {tid}. Please keep your transaction messages and screenshots."
        )
    return f"{CLOSING_HI} Aapka ticket ID {tid} hai."


def already_filed(grievance: Grievance) -> bool:
    cid = str(grievance.call_id)
    if cid in _FILED_CALL_IDS:
        return True
    if grievance.ticket_id and grievance.completion_status == CompletionStatus.COMPLETED:
        return True
    return False


def file_grievance(grievance: Grievance) -> tuple[str, str, bool]:
    """Persist validated grievance once.

    Returns ``(ticket_id, path, created)``.
    Repeat calls for the same call_id return the existing ticket without a second insert.
    """
    cid = str(grievance.call_id)
    if already_filed(grievance) and grievance.ticket_id:
        path = get_settings().grievance_dir() / f"{grievance.call_id}.json"
        log_event(
            "GRIEVANCE",
            "duplicate_file_skipped",
            call_id=cid,
            ticket_id=grievance.ticket_id,
        )
        return grievance.ticket_id, str(path), False

    if not grievance.ticket_id:
        grievance.ticket_id = assign_ticket_id(grievance.call_id)

    path = get_settings().grievance_dir() / f"{grievance.call_id}.json"
    try:
        path.write_text(
            json.dumps(grievance.dump_public(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        log_event(
            "GRIEVANCE",
            "file_write_failed",
            call_id=cid,
            error=str(exc)[:200],
        )
        # Do not leave a ticket id without a durable record.
        if cid not in _FILED_CALL_IDS:
            grievance.ticket_id = None
        raise

    _FILED_CALL_IDS.add(cid)
    log_event(
        "GRIEVANCE",
        "filed",
        call_id=cid,
        ticket_id=grievance.ticket_id,
        path=str(path),
    )
    return grievance.ticket_id, str(path), True


def reset_filing_guard_for_tests() -> None:
    """Test-only: clear in-process duplicate set."""
    _FILED_CALL_IDS.clear()
