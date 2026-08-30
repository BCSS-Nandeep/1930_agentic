"""Architecture X-ray / turn-trace unit tests (no live LLM)."""

from __future__ import annotations

from app.monitoring.trace import (
    TRACE_STORE,
    TurnTrace,
    begin_turn,
    end_turn,
    financial_xray_summary,
    redact_text,
)


def test_financial_xray_summary_legs():
    fl = {
        "amount": 25000,
        "debit_legs": [{"amount": 10000, "count": 2}, {"amount": 5000, "count": 1}],
        "total_amount": 25000,
    }
    x = financial_xray_summary(fl)
    assert x["computed_total"] == 25000
    assert len(x["legs"]) == 2


def test_redact_masks_phone_keeps_amount():
    text = "mera number 9876543210 hai aur 10000 kata"
    out = redact_text(text)
    assert "9876543210" not in out or "REDACTED" in out
    assert "10000" in out


def test_turn_trace_stages_and_store():
    TRACE_STORE._by_trace.clear()
    TRACE_STORE._order.clear()
    TRACE_STORE._by_session.clear()

    tr = begin_turn(
        session_id="s1",
        call_id="c1",
        turn_id=3,
        phase="DETAIL_COLLECTION",
        previous_phase="DISCOVERY",
        user_text="दो बार 10000 और एक बार 5000",
        facts_before={"financial_loss": {"amount": None}},
    )
    with tr.stage("control_router") as bag:
        bag["decision"] = "none"
    with tr.stage("finance") as bag:
        bag["output_summary"] = financial_xray_summary(
            {
                "amount": 25000,
                "debit_legs": [{"amount": 10000, "count": 2}, {"amount": 5000, "count": 1}],
            }
        )
        bag["decision"] = "normalize_totals"
    tr.record_llm(purpose="understand", model="qwen3:14b", provider="ollama", latency_ms=420)
    end_turn(
        tr,
        reply="Samajh gaya. total ₹25,000. Kya ye sahi hai?",
        phase="DETAIL_COLLECTION",
        action="amount_confirm",
        facts_after={
            "financial_loss": {
                "amount": 25000,
                "debit_legs": [{"amount": 10000, "count": 2}, {"amount": 5000, "count": 1}],
            }
        },
    )
    stored = TRACE_STORE.get(tr.trace_id)
    assert stored is not None
    assert stored.agent_action == "amount_confirm"
    assert any(s.component == "finance" for s in stored.stages)
    assert stored.facts_after.get("computed_total") == 25000
    timeline = stored.timeline_text()
    assert "TRACE" in timeline
    assert "finance" in timeline
    assert len(stored.llm_calls) == 1


def test_collapsed_vs_legs_visible_in_fact_changes():
    tr = TurnTrace(trace_id="t1", session_id="s", call_id="c", turn_id=1)
    tr.set_fact_diff(
        {"financial_loss": {"amount": 30000, "amount_per_transaction": 10000, "transaction_count": 3}},
        {
            "financial_loss": {
                "amount": 25000,
                "debit_legs": [{"amount": 10000, "count": 2}, {"amount": 5000, "count": 1}],
            }
        },
    )
    assert any(c["field"] == "financial_loss.xray" for c in tr.fact_changes)
    after = next(c for c in tr.fact_changes if c["field"] == "financial_loss.xray")["after"]
    assert after.get("computed_total") == 25000
