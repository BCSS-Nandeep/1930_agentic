"""LangGraph orchestration + idempotent filing tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from app.agent.agent import GrievanceAgent
from app.agent.filing import (
    already_filed,
    assign_ticket_id,
    closing_with_ticket,
    file_grievance,
    reset_filing_guard_for_tests,
)
from app.agent.langgraph_runtime import (
    get_compiled_graph,
    langgraph_available,
    reset_compiled_graph_for_tests,
)
from app.agent.schema import CompletionStatus, Grievance
from app.conversation.session import SESSIONS
from app.llm.client import _parse_json_object


@pytest.fixture(autouse=True)
def _reset_guards(tmp_path, monkeypatch):
    reset_filing_guard_for_tests()
    monkeypatch.setenv("GRIEVANCE_OUTPUT_DIR", str(tmp_path / "grievances"))
    from app.config import get_settings

    get_settings.cache_clear()
    yield
    reset_filing_guard_for_tests()
    get_settings.cache_clear()
    reset_compiled_graph_for_tests()


def test_langgraph_available_and_compiles():
    if not langgraph_available():
        pytest.skip("langgraph not installed")
    g = get_compiled_graph()
    assert g is not None
    # Compiled graph exposes nodes
    names = set(getattr(g, "nodes", {}) or {})
    assert "receive" in names or hasattr(g, "ainvoke")


def test_parse_json_object_rejects_malformed():
    assert _parse_json_object("not json") is None
    assert _parse_json_object('{"a": 1}') == {"a": 1}
    assert _parse_json_object("here is {\"ok\": true} trailing") == {"ok": True}


def test_file_grievance_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("GRIEVANCE_OUTPUT_DIR", str(tmp_path / "g"))
    from app.config import get_settings

    get_settings.cache_clear()
    g = Grievance()
    g.confirmed = True
    g.completion_status = CompletionStatus.COMPLETED
    tid1, path1, created1 = file_grievance(g)
    assert created1 is True
    assert tid1.startswith("1930-")
    assert Path(path1).exists()
    tid2, path2, created2 = file_grievance(g)
    assert created2 is False
    assert tid2 == tid1
    assert path2 == path1
    # Only one JSON file
    files = list(Path(path1).parent.glob("*.json"))
    assert len(files) == 1


def test_file_grievance_write_failure_clears_ticket(tmp_path, monkeypatch):
    monkeypatch.setenv("GRIEVANCE_OUTPUT_DIR", str(tmp_path / "readonly"))
    from app.config import get_settings

    get_settings.cache_clear()
    g = Grievance()
    g.confirmed = True
    g.completion_status = CompletionStatus.COMPLETED
    out = get_settings().grievance_dir()
    # Make directory unwritable by replacing write_text
    with patch.object(Path, "write_text", side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            file_grievance(g)
    assert g.ticket_id is None
    assert not already_filed(g)


def test_closing_includes_ticket():
    msg = closing_with_ticket("1930-ABCDEF12", "hi")
    assert "1930-ABCDEF12" in msg
    assert "taiyaar" in msg.lower() or "grievance" in msg.lower()


@pytest.mark.asyncio
async def test_orchestrator_marks_graph_path():
    agent = GrievanceAgent()
    s = SESSIONS.create(caller_phone="lg")
    r = await agent.turn(s, "")
    assert r.reply
    assert r.debug.get("orchestrator") in {"langgraph", "linear"}
    if r.debug.get("orchestrator") == "langgraph":
        assert "receive" in (r.debug.get("graph_path") or [])
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_correction_preserves_session_across_graph_turns():
    agent = GrievanceAgent()
    s = SESSIONS.create(caller_phone="corr")
    await agent.turn(s, "")
    await agent.turn(s, "Mere account se 50000 rupaye UPI se chale gaye aaj subah SBI se.")
    assert s.grievance.financial_loss.amount == 50000
    await agent.turn(s, "Actually amount 45,000 tha.")
    assert s.grievance.financial_loss.amount == 45000
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_extract_error_recovers_without_crash(monkeypatch):
    agent = GrievanceAgent()
    s = SESSIONS.create(caller_phone="rec")
    await agent.turn(s, "")
    calls = {"n": 0}

    async def boom(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("malformed structured output")
        return {
            "incident.description": "UPI fraud",
            "financial_loss.occurred": True,
            "financial_loss.amount": 1000,
            "incident.fraud_category": "UPI_FRAUD",
            "transaction.method": "UPI",
        }

    monkeypatch.setattr("app.agent.graph_nodes.extract_grievance_information", boom)
    r = await agent.turn(s, "Mere 1000 rupaye UPI se chale gaye.")
    assert r.done is False
    assert r.reply
    # Either recovered on retry (n>=2) or exhausted with graceful reply
    assert calls["n"] >= 1
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_duplicate_finalize_same_ticket(tmp_path, monkeypatch):
    monkeypatch.setenv("GRIEVANCE_OUTPUT_DIR", str(tmp_path / "dup"))
    from app.config import get_settings

    get_settings.cache_clear()
    agent = GrievanceAgent()
    s = SESSIONS.create(caller_phone="dup")
    s.grievance.confirmed = True
    s.grievance.completion_status = CompletionStatus.COMPLETED
    s.awaiting_confirmation = False
    d1 = agent._finalize(s, {})
    assert d1.done is True
    tid = s.grievance.ticket_id
    assert tid
    d2 = agent._finalize(s, {})
    assert d2.done is True
    assert s.grievance.ticket_id == tid
    assert d2.debug.get("duplicate_file") is True
    files = list(get_settings().grievance_dir().glob("*.json"))
    assert len(files) == 1
    SESSIONS.drop(str(s.call_id))


def test_assign_ticket_stable_prefix():
    g = Grievance()
    t = assign_ticket_id(g.call_id)
    assert t.startswith("1930-")
    assert len(t) == 13  # 1930- + 8 hex chars
