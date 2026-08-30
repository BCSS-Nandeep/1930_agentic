"""Read-only semantic tool loop tests — no workflow authority."""

from __future__ import annotations

import pytest

from app.agent.semantic_tools import (
    _finish_from_observations,
    run_semantic_tool,
    should_run_tool_loop,
    tool_classify_amount_roles,
    tool_list_amounts,
    tool_resolve_amount_reference,
)


def test_should_run_on_multi_amount():
    text = "मैं 2000 के प्रोडक्ट लिया फिर अकाउंट से 10000 कट हुआ"
    assert should_run_tool_loop(text) is True


def test_list_and_classify_prefers_fraud_loss():
    text = "मैं 2000 के एक प्रोडक्ट लिया था वह दबे तो मेरा अकाउंट से 10000 कट हुआ"
    ctx = {"transcript": text, "current_public": {}}
    listed = tool_list_amounts({}, ctx)
    assert listed["count"] >= 2
    classified = tool_classify_amount_roles({}, ctx)
    assert classified["suggested_fraud_loss_amount"] == 10000.0
    roles = {c["value"]: c["role"] for c in classified["competing_amounts"]}
    assert roles.get(2000.0) == "product_price"
    assert roles.get(10000.0) == "fraud_loss"


def test_resolve_reference_uses_known_amount():
    ctx = {
        "transcript": "wahi amount do baar",
        "current_public": {"financial_loss": {"amount": 10000, "amount_per_transaction": 10000}},
    }
    res = tool_resolve_amount_reference({}, ctx)
    assert res["reference_detected"] is True
    assert res["resolved_amount"] == 10000.0


def test_disallowed_tool_rejected():
    res = run_semantic_tool("delete_case", {}, {"transcript": "x"})
    assert res.ok is False
    assert res.error == "tool_not_allowed"


def test_finish_from_observations_grounded():
    obs = [
        {
            "tool": "classify_amount_roles",
            "result": {
                "competing_amounts": [
                    {"value": 2000.0, "role": "product_price"},
                    {"value": 10000.0, "role": "fraud_loss"},
                ],
                "suggested_fraud_loss_amount": 10000.0,
            },
        }
    ]
    finished = _finish_from_observations("2000 product 10000 cut", obs, None)
    assert finished["amount_per_transaction"] == 10000.0
    assert finished["financial_loss_occurred"] is True


@pytest.mark.asyncio
async def test_tool_loop_works_without_llm_via_seed(monkeypatch):
    from app.agent import semantic_tools as st

    class _S:
        llm_configured = True
        semantic_tool_loop_enabled = True
        semantic_tool_loop_max_steps = 2

    monkeypatch.setattr(st, "get_settings", lambda: _S())

    async def _no_llm(*_a, **_k):
        return {"action": "finish", "confidence": 0.9}

    monkeypatch.setattr(st, "complete_json", _no_llm)
    text = "मैं 2000 के प्रोडक्ट लिया फिर 10000 कट हुआ"
    data, trace = await st.semantic_tool_loop(text, {})
    assert data is not None
    assert data["amount_per_transaction"] == 10000.0
    assert trace.observations
