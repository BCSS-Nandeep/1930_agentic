from app.agent.schema import FraudType, Grievance
from app.agent.question_engine import get_missing_required_fields, is_grievance_complete, select_next_question
from app.agent.validator import apply_patch


def test_valid_grievance_defaults_nulls():
    g = Grievance()
    d = g.dump_public()
    assert d["victim"]["name"] is None
    assert d["confirmed"] is False
    assert d["fraud_category"] is None


def test_missing_required_when_unknown():
    g = Grievance()
    missing = get_missing_required_fields(g)
    assert "incident.description" in missing
    assert is_grievance_complete(g) is False


def test_upi_conditional_utr_not_required_if_unknown():
    g = Grievance()
    apply_patch(
        g,
        {
            "incident.fraud_category": FraudType.UPI_FRAUD,
            "incident.description": "UPI fraud",
            "financial_loss.occurred": True,
            "financial_loss.amount": 50000,
            "incident.date": "2026-08-18",
            "transaction.method": "UPI",
            "transaction.bank": "SBI",
            "transaction.utr_unknown": True,
        },
    )
    assert "transaction.utr" not in get_missing_required_fields(g)


def test_no_loss_skips_transaction_amount():
    g = Grievance()
    apply_patch(
        g,
        {
            "incident.fraud_category": FraudType.PHISHING,
            "incident.description": "phishing attempt",
            "financial_loss.occurred": False,
            "incident.how_contacted": "SMS",
        },
    )
    missing = get_missing_required_fields(g)
    assert "financial_loss.amount" not in missing
    assert "transaction.method" not in missing
