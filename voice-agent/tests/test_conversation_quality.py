"""Loop detection and conversation-quality scenarios. No Twilio."""

from __future__ import annotations

import re

import pytest

from app.agent.agent import GrievanceAgent
from app.agent.extraction import heuristic_extract
from app.agent.repair import repair_stt as repair
from app.agent.schema import FraudType
from app.conversation.session import SESSIONS


def _norm_q(text: str) -> str:
    t = text.lower()
    t = re.sub(r"[^\w\s₹]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


LOSS_INTENT = ("paisa", "paise", "rakaam", "amount", "loss", "नुकसान", "पैसे")


def _is_loss_question(text: str) -> bool:
    t = text.lower()
    if any(w in t for w in ("kitni rakaam", "kitna paisa", "kaise gaye", "how much", "utr")):
        return False
    return bool(re.search(r"(koshish|money lost|paisa gaya ya|paise gaya ya|did you lose)", t))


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


def test_stt_ling_to_link():
    assert "लिंक" in repair("मैंने एक लिंग दबाया वेबसाइट पर")


def test_loss_from_brother_account_devanagari():
    patch = heuristic_extract("मेरे भाई के अकाउंट से पैसे चले गए।", "2026-08-18T10:00:00+00:00")
    assert patch.get("financial_loss.occurred") is True
    assert patch.get("incident.affected_person") == "brother"


def test_website_is_not_immediately_phishing():
    patch = heuristic_extract("मैं एक वेबसाइट पर गया था और उस पर एक लिंक दबाया।", "2026-08-18T10:00:00+00:00")
    assert patch.get("incident.fraud_category") != FraudType.PHISHING


@pytest.mark.asyncio
async def test_golden_website_link_brother_amount_upi():
    s, replies, fields = await _play(
        [
            "मैं एक वेबसाइट पर गया था।",
            "उस पर एक लिंक था और मैंने लिंक दबाया।",
            "मेरे भाई के अकाउंट से पैसे चले गए।",
            "पचास हजार।",
            "UPI से।",
            "हाँ, SMS में है।",
        ]
    )
    blob = " ".join(replies).lower()
    assert fields[0] in {"story.website_aftermath", "story.after_click"}
    assert "financial_loss.occurred" not in fields[:3]
    assert s.grievance.financial_loss.occurred is True
    assert s.grievance.financial_loss.amount == 50000
    assert s.grievance.transaction.method == "UPI"
    assert s.grievance.incident.affected_person == "brother"
    assert fields.count("financial_loss.occurred") == 0
    assert any("50000" in r or "50,000" in r or "₹50" in r for r in replies)
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_loop_detector_does_not_repeat_loss_question():
    s, replies, fields = await _play(
        [
            "मैं एक वेबसाइट पर गया था और उस पर एक लिंक दबाया।",
            "मेरे भाई के अकाउंट से पैसे चले गए।",
            "हाँ, पैसे चले गए।",
        ]
    )
    loss_fields = [f for f in fields if f == "financial_loss.occurred"]
    assert len(loss_fields) <= 1
    assert s.grievance.financial_loss.occurred is True
    # Same semantic loss question must not be the last three replies.
    loss_replies = [r for r in replies if _is_loss_question(r)]
    assert len(loss_replies) <= 1
    SESSIONS.drop(str(s.call_id))


SCENARIOS = [
    ("upi", ["Mere account se pachaas hazaar rupaye UPI se chale gaye aaj SBI se.", "UTR nahi pata.", "haan"]),
    ("bank_transfer", ["NEFT se 20000 rupaye galat account mein chale gaye kal.", "IMPS nahi, NEFT.", "nahi pata UTR", "haan"]),
    ("card", ["Mera debit card swipe hua 8000 ka, maine nahi kiya.", "HDFC card tha.", "haan"]),
    ("phishing", ["Ek website par link dabaya, phir bhai ke account se paise chale gaye.", "pachaas hazaar", "UPI", "nahi pata", "haan"]),
    ("kyc", ["Bank ke naam se KYC update ke liye call aaya, OTP manga.", "paise nahi gaye, koshish thi.", "haan"]),
    ("investment", ["Telegram pe trading tips, 30000 invest kiye wapas nahi aaye.", "UPI se diye.", "nahi pata", "haan"]),
    ("job", ["Naukri ke liye registration fee 15000 maangi, diye, job nahi mili.", "PhonePe se.", "nahi pata", "haan"]),
    ("shopping", ["Flipkart jaisi site se order kiya, paisa kat gaya, product nahi aaya 7000.", "UPI", "nahi pata", "haan"]),
    ("impersonation", ["RBI officer banke call aaya, account freeze ki dhamki.", "maine paise nahi bheje.", "haan"]),
    ("digital_arrest", ["Video call pe CBI bane, digital arrest bola.", "koshish hui paise nahi diye.", "haan"]),
    ("remote", ["AnyDesk install karwaya, phir account se paise nikal gaye 12000.", "UPI", "nahi pata", "haan"]),
    ("social", ["Instagram pe friend banke paise maange, 5000 bhej diye UPI se.", "nahi pata", "haan"]),
    ("no_loss", ["Scam call aaya lekin maine paise nahi bheje.", "haan"]),
    ("attempt", ["Link aaya tha phishing, maine click nahi kiya, koshish hui.", "haan"]),
    ("unknown_txn", ["Account se paise gaye, kaise gaye pata nahi, 10000.", "nahi pata method", "nahi pata", "haan"]),
    ("unsure_amount", ["Paise chale gaye UPI se, 40 ya 45 hazaar ke aas paas.", "SBI", "nahi pata", "haan"]),
    ("unsure_date", ["UPI se 15000 gaye, din yaad nahi.", "PhonePe", "yaad nahi", "haan"]),
    ("correction", ["Mere account se 50000 UPI se chale gaye aaj.", "Nahi, shayad paintalis hazaar the.", "nahi pata", "haan"]),
    ("multi_fact", ["Kal raat das baje SBI se Google Pay se 25 hazaar chale gaye.", "nahi pata", "haan"]),
    ("irrelevant", ["Mera mood kharab hai. Haan website thi. Phir paise chale gaye 8000 UPI se.", "nahi pata", "haan"]),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("name,utterances", SCENARIOS, ids=[s[0] for s in SCENARIOS])
async def test_scenario_progresses_without_loss_loop(name, utterances):
    s, replies, fields = await _play(utterances)
    assert len(replies) == len(utterances) or s.grievance.confirmed
    loss_asks = fields.count("financial_loss.occurred")
    assert loss_asks <= 1
    if name in {"upi", "multi_fact", "phishing", "correction"}:
        assert s.grievance.financial_loss.occurred is True
    if name == "no_loss":
        assert s.grievance.financial_loss.occurred is False
    if name == "unsure_amount":
        assert s.grievance.financial_loss.amount_min == 40000
        assert s.grievance.financial_loss.amount_max == 45000
    if name == "multi_fact":
        assert s.grievance.financial_loss.amount == 25000
        assert s.grievance.transaction.bank == "SBI"
        assert s.grievance.transaction.payment_platform == "Google Pay"
    if name == "correction":
        assert s.grievance.financial_loss.amount in {45000, 50000}
    SESSIONS.drop(str(s.call_id))


def test_hindi_method_bank_amount_date():
    from app.agent.extraction import heuristic_extract, is_greeting

    assert is_greeting("गुड मॉर्निंग")
    assert heuristic_extract("गुड मॉर्निंग", "2026-08-18T10:00:00+00:00").get("incident.description") is None
    p = heuristic_extract("बैंक ट्रांसफर", "2026-08-18T10:00:00+00:00")
    assert p.get("transaction.method") == "bank transfer"
    p = heuristic_extract("यूपीआई", "2026-08-18T10:00:00+00:00")
    assert p.get("transaction.method") == "UPI"
    p = heuristic_extract("एसबीआई बैंक फोनपे", "2026-08-18T10:00:00+00:00")
    assert p.get("transaction.bank") == "SBI"
    assert p.get("transaction.payment_platform") == "PhonePe"
    p = heuristic_extract("हां जी बताओ आज यह गायब हुआ पैसा", "2026-08-18T10:00:00+00:00")
    assert p.get("incident.date") == "2026-08-18"
    p = heuristic_extract("मेरे नाम नदीप है", "2026-08-18T10:00:00+00:00")
    assert p.get("victim.name")
    from app.agent.confirmation import is_affirmative

    assert is_affirmative("बिल्कुल सही है")
    assert is_affirmative("सही है")


@pytest.mark.asyncio
async def test_live_hindi_morning_flow_confirms_once():
    s, replies, fields = await _play(
        [
            "गुड मॉर्निंग",
            "पैसा गया",
            "5000",
            "बैंक ट्रांसफर",
            "यूपीआई",
            "हां जी बताओ आज यह गायब हुआ पैसा",
            "एसबीआई बैंक फोनपे",
            "फोन नंबर कुछ नहीं है",
            "मेरे नाम नदीप है",
            "बिल्कुल सही है",
        ]
    )
    assert s.grievance.financial_loss.amount == 5000
    assert s.grievance.transaction.method == "UPI"
    assert s.grievance.transaction.bank == "SBI"
    assert s.grievance.incident.date == "2026-08-18"
    assert s.grievance.confirmed is True
    assert any("grievance ki jankari" in r.lower() or "taiyaar" in r.lower() for r in replies)
    SESSIONS.drop(str(s.call_id))
