"""LanguageAgent — plug-and-play LLM-first language brain (unit tests, no live LLM)."""

from __future__ import annotations

from app.agent.finance import apply_financial_semantics
from app.agent.language_agent import understanding_to_patch


def test_understanding_to_patch_grounds_fraud_loss_not_product():
    transcript = "Amazon pe 2000 ka phone, lekin 10000 do baar kat gaye"
    data = {
        "situation_summary": "Amazon link fraud with repeated debit",
        "financial_loss_occurred": True,
        "amount_per_transaction": 10000,
        "transaction_count": 2,
        "competing_amounts": [
            {"value": 2000, "role": "product_price"},
            {"value": 10000, "role": "fraud_loss"},
        ],
        "platform": "Amazon",
        "confidence": 0.9,
    }
    patch = understanding_to_patch(data, transcript)
    assert patch["financial_loss.amount_per_transaction"] == 10000.0
    assert patch["financial_loss.transaction_count"] == 2
    assert patch.get("transaction.payment_platform") == "Amazon"
    merged = apply_financial_semantics(patch, {}, transcript=transcript)
    assert merged["financial_loss.amount"] == 20000.0
    assert merged["financial_loss.total_amount"] == 20000.0


def test_understanding_heterogeneous_debit_legs():
    transcript = "मेरा पैसा दो बार 10000 और एक बार 5000 कट हुआ"
    data = {
        "financial_loss_occurred": True,
        "debit_legs": [{"amount": 10000, "count": 2}, {"amount": 5000, "count": 1}],
        "amount_per_transaction": 10000,
        "transaction_count": 3,  # wrong collapsed guess — ignored when legs present
        "confidence": 0.95,
    }
    patch = understanding_to_patch(data, transcript)
    assert "financial_loss.transaction_count" not in patch
    assert patch["financial_loss.debit_legs"] == [
        {"amount": 10000.0, "count": 2},
        {"amount": 5000.0, "count": 1},
    ]
    merged = apply_financial_semantics(patch, {}, transcript=transcript)
    assert merged["financial_loss.amount"] == 25000.0


def test_understanding_rejects_ungrounded_amount():
    transcript = "paisa kat gaya"
    data = {
        "amount_per_transaction": 50000,
        "transaction_count": 1,
        "financial_loss_occurred": True,
    }
    patch = understanding_to_patch(data, transcript)
    assert "financial_loss.amount" not in patch
    assert "financial_loss.amount_per_transaction" not in patch


def test_config_language_agent_mode_default():
    from app.config import get_settings

    get_settings.cache_clear()
    s = get_settings()
    assert (s.language_agent_mode or "").strip().lower() in {
        "agentic",
        "llm_first",
        "hybrid",
        "heuristic",
    }
    assert s.is_agentic_language or (s.language_agent_mode or "").lower() == "heuristic"


def test_understanding_transaction_groups_schema():
    transcript = "मेरा पैसा दो बार 10000 और एक बार 5000 कट हुआ"
    data = {
        "intent": "provide_info",
        "language": "hi",
        "situation_summary": "Multiple debits",
        "facts": {
            "financial_loss_occurred": True,
            "transaction_groups": [
                {"amount": 10000, "count": 2, "status": "debited"},
                {"amount": 5000, "count": 1, "status": "debited"},
            ],
        },
        "confidence": 0.92,
    }
    patch = understanding_to_patch(data, transcript)
    assert patch["financial_loss.debit_legs"] == [
        {"amount": 10000.0, "count": 2},
        {"amount": 5000.0, "count": 1},
    ]
    merged = apply_financial_semantics(patch, {}, transcript=transcript)
    assert merged["financial_loss.amount"] == 25000.0


def test_deterministic_critic_flags_collapsed_legs():
    from app.agent.language_agent import _deterministic_leg_critic

    transcript = "दो बार 10000 और एक बार 5000"
    bad_patch = {
        "financial_loss.amount_per_transaction": 10000,
        "financial_loss.transaction_count": 3,
        "financial_loss.amount": 30000,
    }
    result = _deterministic_leg_critic(transcript, bad_patch)
    assert result is not None
    assert result.status == "invalid"
