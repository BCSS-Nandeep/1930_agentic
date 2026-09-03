"""Adaptive, human-like intake: multi-fact turns, memory, dates, declined details.

These cover the behaviours that made the agent feel like a form: asking for one
field at a time, losing earlier answers, storing the discovery date as the
incident date, and looping on optional details.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.agent.agent import GrievanceAgent
from app.agent.case_summary import build_case_description, natural_summary
from app.agent.extraction import heuristic_extract
from app.agent.question_engine import get_missing_required_fields, is_grievance_complete
from app.agent.question_planner import FOLLOWUP_OPEN_ACCOUNT
from app.agent.schema import FraudType
from app.agent.timeref import local_today, resolve_dates
from app.conversation.session import SESSIONS

CALL_START = "2026-09-03T11:00:00+00:00"
TODAY = local_today(CALL_START)
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()
DAY_BEFORE = (TODAY - timedelta(days=2)).isoformat()


async def _play(utterances: list[str]):
    agent = GrievanceAgent()
    s = SESSIONS.create(caller_phone="test")
    replies: list[str] = []
    fields: list[str | None] = []
    await agent.turn(s, "")
    for u in utterances:
        r = await agent.turn(s, u)
        replies.append(r.reply)
        fields.append(r.next_field)
        if r.done:
            break
    return s, replies, fields


# --- TEST 1: several facts from one sentence -------------------------------


def test_one_message_yields_amount_method_and_both_dates():
    patch = heuristic_extract("मेरे 50 हजार कल कार्ड से कट गए और आज पता चला", CALL_START)
    assert patch.get("financial_loss.amount") == 50000
    assert patch.get("financial_loss.occurred") is True
    assert patch.get("transaction.method") == "card"
    assert patch.get("incident.fraud_category") == FraudType.CARD_FRAUD
    assert patch.get("incident.date") == YESTERDAY
    assert patch.get("incident.discovered_date") == TODAY.isoformat()


@pytest.mark.asyncio
async def test_multi_fact_turn_does_not_re_ask_amount_method_or_date():
    s, replies, fields = await _play(["मेरे 50 हजार कल कार्ड से कट गए और आज पता चला"])
    g = s.grievance
    assert g.financial_loss.amount == 50000
    assert g.transaction.method == "card"
    assert g.incident.date == YESTERDAY
    assert g.incident.discovered_date == TODAY.isoformat()
    # Nothing required is outstanding, so the agent must not ask a slot question.
    assert get_missing_required_fields(g, s.ask_counts, s.unavailable_fields) == []
    assert fields[0] not in {
        "financial_loss.amount",
        "transaction.method",
        "incident.date",
        "financial_loss.occurred",
    }
    SESSIONS.drop(str(s.call_id))


# --- TEST 2: a thin opener earns an open question, not a field --------------


@pytest.mark.asyncio
async def test_thin_opener_invites_the_story_instead_of_a_single_field():
    s, replies, fields = await _play(["मेरा पैसा गया था"])
    assert fields[0] == FOLLOWUP_OPEN_ACCOUNT
    reply = replies[0].lower()
    assert "kitni rakaam" not in reply
    assert "how much" not in reply
    SESSIONS.drop(str(s.call_id))


# --- TEST 3: facts accumulate across turns ---------------------------------


@pytest.mark.asyncio
async def test_facts_from_separate_turns_are_all_remembered():
    s, replies, fields = await _play(["50000 चला गया", "कार्ड से चला गया", "कल हुआ"])
    g = s.grievance
    assert g.financial_loss.amount == 50000
    assert g.transaction.method == "card"
    assert g.incident.date == YESTERDAY
    assert g.financial_loss.occurred is True
    SESSIONS.drop(str(s.call_id))


# --- TEST 4 / 5: declined details are accepted, never looped on -------------


@pytest.mark.asyncio
async def test_unknown_bank_is_accepted_and_not_asked_again():
    s, replies, fields = await _play(
        ["UPI se 20000 kal chale gaye.", "मुझे बैंक का नाम नहीं पता"]
    )
    assert "transaction.bank" in s.unavailable_fields
    assert s.grievance.transaction.bank is None
    # No later turn may target the bank again.
    for _ in range(3):
        r = await GrievanceAgent().turn(s, "haan")
        assert r.next_field != "transaction.bank"
        if r.done:
            break
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_missing_transaction_id_does_not_block_completion():
    s, replies, fields = await _play(
        ["UPI se 20000 kal chale gaye.", "मेरे पास transaction ID नहीं है"]
    )
    assert "transaction.utr" in s.unavailable_fields
    assert "transaction.utr" not in get_missing_required_fields(
        s.grievance, s.ask_counts, s.unavailable_fields
    )
    assert is_grievance_complete(s.grievance, s.ask_counts, s.unavailable_fields)
    SESSIONS.drop(str(s.call_id))


def test_optional_identifiers_are_never_required():
    from app.agent.question_engine import OPTIONAL_FIELD_KEYS, REQUIRED_FIELD_KEYS

    for key in ("transaction.bank", "transaction.utr", "transaction.upi_id", "suspect.phone"):
        assert key in OPTIONAL_FIELD_KEYS
        assert key not in REQUIRED_FIELD_KEYS


# --- TEST 6: incident date is not overwritten by the discovery date ---------


def test_incident_and_discovery_dates_stay_separate():
    patch = heuristic_extract("कल पैसा गया था और आज मुझे पता चला", CALL_START)
    assert patch.get("incident.date") == YESTERDAY
    assert patch.get("incident.discovered_date") == TODAY.isoformat()


def test_relative_dates_resolve_against_local_today():
    assert resolve_dates("आज", TODAY).incident_date == TODAY.isoformat()
    assert resolve_dates("कल", TODAY).incident_date == YESTERDAY
    assert resolve_dates("परसों", TODAY).incident_date == DAY_BEFORE
    assert resolve_dates("yesterday", TODAY).incident_date == YESTERDAY
    # "kal" inside another word must not be read as a date.
    assert resolve_dates("paise nikal gaye", TODAY).incident_date is None
    assert resolve_dates("मेरे खाते से पैसा निकल गया", TODAY).incident_date is None


def test_discovery_only_utterance_leaves_incident_date_unknown():
    reading = resolve_dates("आज पता चला", TODAY)
    assert reading.incident_date is None
    assert reading.discovered_date == TODAY.isoformat()


# --- Output hygiene: no internal field state reaches the caller ------------


def test_summary_omits_unknown_facts_instead_of_naming_them():
    from app.agent.schema import Grievance
    from app.agent.validator import apply_patch

    g = Grievance()
    apply_patch(
        g,
        {
            "incident.fraud_category": FraudType.CARD_FRAUD,
            "incident.victim_statement": "card se paise kat gaye",
            "financial_loss.occurred": True,
            "financial_loss.amount": 50000,
            "transaction.method": "card",
            "incident.date": YESTERDAY,
            "incident.discovered_date": TODAY.isoformat(),
        },
    )
    spoken = natural_summary(g, "hi", today=TODAY)
    leaks = (
        "specified nahi",
        "not specified",
        "null",
        "unknown",
        "extraction",
        "schema",
        "confidence",
        "field",
    )
    for leak in leaks:
        assert leak not in spoken.lower(), spoken
    assert "50,000" in spoken
    assert "kal" in spoken  # incident date spoken naturally
    assert "aaj" in spoken  # discovery date spoken naturally


def test_filed_description_is_structured_not_concatenated_utterances():
    s = SESSIONS.create()
    g = s.grievance
    from app.agent.validator import apply_patch

    for utterance in ("मेरा पैसा गया था", "50000 चला गया", "कार्ड से चला गया"):
        apply_patch(g, {"incident.victim_statement": utterance})
    apply_patch(
        g,
        {
            "incident.fraud_category": FraudType.CARD_FRAUD,
            "financial_loss.occurred": True,
            "financial_loss.amount": 50000,
            "transaction.method": "card",
            "incident.date": YESTERDAY,
            "incident.discovered_date": TODAY.isoformat(),
        },
    )
    description = build_case_description(g)
    assert "card fraud" in description.lower()
    assert "50,000" in description
    assert YESTERDAY in description
    assert TODAY.isoformat() in description
    # The raw caller utterances are preserved separately, not glued into the description.
    assert "चला गया" not in description
    assert "चला गया" in (g.incident.victim_statement or "")
    # And the accumulation is not logged as if the caller corrected themselves.
    assert not any(c.field == "incident.victim_statement" for c in g.corrections)
    SESSIONS.drop(str(s.call_id))
