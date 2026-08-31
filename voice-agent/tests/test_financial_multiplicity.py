"""Financial multiplicity + multilingual extraction regression tests."""

from __future__ import annotations

import pytest

from app.agent.agent import GrievanceAgent
from app.agent.extraction import heuristic_extract
from app.agent.finance import (
    apply_financial_semantics,
    financial_confirm_needed,
    parse_debit_legs,
    parse_transaction_count,
    spoken_financial_confirm,
)
from app.agent.nlg import validate_nlg_response
from app.agent.schema import FinancialLoss, Grievance
from app.agent.state import ConversationPhase
from app.conversation.session import SESSIONS

LOSS_MULTILINGUAL = [
    "मेरा पैसा कट गया",
    "मेरा पैसा दो बार कट हुआ",
    "पैसे दो बार कटे",
    "मेरे खाते से पैसा चला गया",
    "मेरे अकाउंट से दो बार पैसे कटे",
    "mera paisa kat gaya",
    "mera paisa do baar cut hua",
    "paise do baar kate",
    "mere account se paise kat gaye",
    "My money was deducted",
    "My money was deducted twice",
    "The amount was debited twice",
]

AMOUNT_PHRASES = [
    ("10000", 10000),
    ("₹10000", 10000),
    ("10k", 10000),
    ("ten thousand", 10000),
]

MULTIPLICITY = [
    ("10000 दो बार", 10000, 2, 20000),
    ("10000 दो बार कटा", 10000, 2, 20000),
    ("10000 do baar kata", 10000, 2, 20000),
    ("₹10000 twice", 10000, 2, 20000),
    ("10k do baar debit hua", 10000, 2, 20000),
    ("5000 three times", 5000, 3, 15000),
]

HETERO_LEGS = [
    ("मेरा पैसा दो बार 10000 और एक बार 5000 कट हुआ", 25000, [(10000, 2), (5000, 1)]),
    ("दो बार 10000 और एक बार 5000", 25000, [(10000, 2), (5000, 1)]),
    ("10000 दो बार और 5000 एक बार", 25000, [(10000, 2), (5000, 1)]),
    ("10000 twice and 5000 once", 25000, [(10000, 2), (5000, 1)]),
    ("5000 teen baar aur 2000 do baar", 19000, [(5000, 3), (2000, 2)]),
]


@pytest.mark.parametrize("text", LOSS_MULTILINGUAL)
def test_multilingual_loss_sets_occurred(text: str):
    patch = heuristic_extract(text, "2026-08-25T00:00:00+00:00")
    assert patch.get("financial_loss.occurred") is True, (text, patch)


@pytest.mark.parametrize("text,expected", AMOUNT_PHRASES)
def test_amount_phrases(text: str, expected: float):
    patch = heuristic_extract(text, "2026-08-25T00:00:00+00:00")
    assert patch.get("financial_loss.amount") == expected or patch.get("financial_loss.amount_per_transaction") == expected


@pytest.mark.parametrize("text,per,count,total", MULTIPLICITY)
def test_multiplicity_normalization(text: str, per: float, count: int, total: float):
    patch = heuristic_extract(text, "2026-08-25T00:00:00+00:00")
    assert patch.get("financial_loss.amount_per_transaction") == per, patch
    assert patch.get("financial_loss.transaction_count") == count, patch
    assert patch.get("financial_loss.total_amount") == total, patch
    assert patch.get("financial_loss.amount") == total, patch


@pytest.mark.parametrize("text,total,legs", HETERO_LEGS)
def test_heterogeneous_debit_legs(text: str, total: float, legs: list[tuple[float, int]]):
    parsed = parse_debit_legs(text)
    assert [(float(x["amount"]), int(x["count"])) for x in parsed] == legs, parsed
    # Must not collapse to single amount × summed counts (the screenshot bug).
    assert parse_transaction_count(text) is None
    patch = heuristic_extract(text, "2026-08-25T00:00:00+00:00")
    assert patch.get("financial_loss.amount") == total, patch
    assert patch.get("financial_loss.total_amount") == total, patch
    assert patch.get("financial_loss.amount_per_transaction") is None, patch
    got = [(float(x["amount"]), int(x["count"])) for x in (patch.get("financial_loss.debit_legs") or [])]
    assert got == legs, patch


def test_spoken_confirm_heterogeneous_not_collapsed():
    g = Grievance(
        financial_loss=FinancialLoss(
            occurred=True,
            amount=25000,
            amount_per_transaction=None,
            transaction_count=3,
            total_amount=25000,
            debit_legs=[{"amount": 10000, "count": 2}, {"amount": 5000, "count": 1}],
        )
    )
    text = spoken_financial_confirm(g, "hi")
    assert "25,000" in text or "25000" in text
    assert "10,000" in text or "10000" in text
    assert "5,000" in text or "5000" in text
    assert "30,000" not in text and "30000" not in text
    assert financial_confirm_needed(g.financial_loss) is True


def test_llm_collapsed_guess_overridden_by_transcript_legs():
    """LLM says 10000×3; transcript says 2×10000 + 1×5000 → code wins."""
    bad = {
        "financial_loss.amount": 10000,
        "financial_loss.amount_per_transaction": 10000,
        "financial_loss.transaction_count": 3,
    }
    transcript = "मेरा पैसा दो बार 10000 और एक बार 5000 कट हुआ"
    fixed = apply_financial_semantics(bad, {}, transcript=transcript)
    assert fixed["financial_loss.amount"] == 25000
    assert fixed["financial_loss.total_amount"] == 25000
    assert fixed.get("financial_loss.amount_per_transaction") is None


def test_once_vs_twice_distinct():
    once = apply_financial_semantics({"financial_loss.amount": 10000})
    twice = apply_financial_semantics(
        {"financial_loss.amount": 10000, "financial_loss.transaction_count": 2}
    )
    assert once["financial_loss.amount"] == 10000
    assert once["financial_loss.transaction_count"] == 1
    assert twice["financial_loss.amount"] == 20000
    assert twice["financial_loss.transaction_count"] == 2
    assert twice["financial_loss.amount_per_transaction"] == 10000


def test_count_only_resolves_against_prior_amount():
    current = {
        "financial_loss": {
            "amount": 10000,
            "amount_per_transaction": 10000,
            "transaction_count": 1,
            "total_amount": 10000,
        }
    }
    patch = apply_financial_semantics({"financial_loss.transaction_count": 2}, current)
    assert patch["financial_loss.amount_per_transaction"] == 10000
    assert patch["financial_loss.transaction_count"] == 2
    assert patch["financial_loss.total_amount"] == 20000
    assert patch["financial_loss.amount"] == 20000


def test_ambiguous_does_not_force_precision():
    assert parse_transaction_count("paisa kaafi gaya") is None
    assert parse_transaction_count("shayad do baar") == 2  # count cue present
    patch = heuristic_extract("lagbhag 10000", "2026-08-25T00:00:00+00:00")
    assert patch.get("financial_loss.approximate") is True


def test_nlg_validation_rejects_wrong_total():
    facts = {"amount_per_transaction": 10000, "transaction_count": 2, "total_amount": 20000}
    assert validate_nlg_response("Samajh gaya. ₹10,000 do baar, total ₹20,000.", facts)
    assert not validate_nlg_response("Total ₹10,000.", facts)


def test_spoken_financial_confirm_uses_deterministic_total():
    g = Grievance(
        financial_loss=FinancialLoss(
            occurred=True,
            amount=20000,
            amount_per_transaction=10000,
            transaction_count=2,
            total_amount=20000,
        )
    )
    text = spoken_financial_confirm(g, "hi")
    assert "20,000" in text or "20000" in text
    assert "10,000" in text or "10000" in text
    assert financial_confirm_needed(g.financial_loss) is True
    g.financial_loss.amount_confirmed = True
    assert financial_confirm_needed(g.financial_loss) is False


@pytest.mark.asyncio
async def test_e2e_part21_multiplicity_confirm():
    agent = GrievanceAgent()
    s = SESSIONS.create()
    await agent.turn(s, "")
    s.last_question_field = "financial_loss.occurred"
    s.phase = ConversationPhase.DISCOVERY

    r1 = await agent.turn(s, "मेरा पैसा दो बार कट हुआ")
    assert s.grievance.financial_loss.occurred is True
    assert "paisa gaya" not in r1.reply.lower() or "kitni" in r1.reply.lower() or "rakam" in r1.reply.lower()

    s.last_question_field = "financial_loss.amount"
    r2 = await agent.turn(s, "10000 दो बार कटवा")
    assert s.grievance.financial_loss.amount_per_transaction == 10000
    assert s.grievance.financial_loss.transaction_count == 2
    assert s.grievance.financial_loss.amount == 20000
    assert s.awaiting_amount_confirm is True
    assert "20,000" in r2.reply or "20000" in r2.reply
    assert "sahi" in r2.reply.lower() or "correct" in r2.reply.lower()

    r3 = await agent.turn(s, "Haan.")
    assert s.grievance.financial_loss.amount_confirmed is True
    assert s.awaiting_amount_confirm is False
    assert "upi" in r3.reply.lower() or "transfer" in r3.reply.lower() or "card" in r3.reply.lower() or "kaise" in r3.reply.lower()
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_context_do_baar_after_amount():
    agent = GrievanceAgent()
    s = SESSIONS.create()
    await agent.turn(s, "")
    s.last_question_field = "financial_loss.amount"
    s.phase = ConversationPhase.DETAIL_COLLECTION
    s.grievance.financial_loss.occurred = True

    await agent.turn(s, "10000")
    assert s.grievance.financial_loss.amount == 10000
    assert int(s.grievance.financial_loss.transaction_count or 1) == 1

    # If already moved past amount, force field back for count-only binding.
    s.last_question_field = "financial_loss.amount"
    if s.grievance.financial_loss.amount_confirmed:
        s.grievance.financial_loss.amount_confirmed = False
    r = await agent.turn(s, "Do baar.")
    assert s.grievance.financial_loss.transaction_count == 2
    assert s.grievance.financial_loss.amount == 20000
    assert s.awaiting_amount_confirm is True
    assert "20,000" in r.reply or "20000" in r.reply
    SESSIONS.drop(str(s.call_id))


def test_prefers_loss_amount_over_product_price():
    text = (
        "मैं 2000 के एक प्रोडक्ट लिया था उनके बाद में एक प्रोडक्ट का "
        "डिलीवरी का मैसेज पर एक लिंक आया था वह दबे तो मेरा अकाउंट से 10000 कट हुआ"
    )
    patch = heuristic_extract(text, "2026-08-25T00:00:00+00:00")
    assert patch.get("financial_loss.amount") == 10000
    assert patch.get("financial_loss.occurred") is True


def test_chala_gaye_sets_loss_occurred():
    patch = heuristic_extract("हाय मेरा पैसा चला गए", "2026-08-25T00:00:00+00:00")
    assert patch.get("financial_loss.occurred") is True


def test_bank_account_phrase_sets_method():
    from app.agent.extraction import bind_last_question, parse_method

    assert parse_method("मेरा बैंक अकाउंट से") == "bank account"
    patch = bind_last_question("मेरा बैंक अकाउंट से", "transaction.method", {})
    assert patch.get("transaction.method") == "bank account"


def test_utr_spaced_digits_not_amount():
    from app.agent.finance import parse_utr_reference, protect_utr_from_amount_patch

    text = "mera UTR 5462 348 481 hai"
    utr = parse_utr_reference(text)
    assert utr == "5462348481"
    patch = heuristic_extract(text, "2026-08-25T00:00:00+00:00")
    assert patch.get("transaction.utr") == "5462348481"
    assert patch.get("financial_loss.amount") is None
    cleaned = protect_utr_from_amount_patch(text, {"financial_loss.amount": 481.0})
    assert "financial_loss.amount" not in cleaned


def test_slot_skip_after_max_asks():
    from app.agent.question_engine import get_missing_required_fields
    from app.agent.question_planner import select_slot
    from app.agent.schema import FraudType, Grievance

    g = Grievance()
    g.incident.description = "UPI fraud call"
    g.incident.fraud_category = FraudType.UPI_FRAUD
    g.financial_loss.occurred = True
    g.financial_loss.amount = 50000.0
    assert "transaction.method" in get_missing_required_fields(g)
    assert "transaction.method" not in get_missing_required_fields(g, {"transaction.method": 2})
    next_field = select_slot(g, set(), "transaction.method", {"transaction.method": 2})
    assert next_field != "transaction.method"


def test_nlg_rejects_casual_slang():
    assert validate_nlg_response("Arre bhai, samajh gaya.", None) is False
    assert validate_nlg_response("Ji, main samajh sakta hoon.", None) is True
