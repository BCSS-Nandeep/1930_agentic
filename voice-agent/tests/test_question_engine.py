from app.agent.schema import FraudType, Grievance
from app.agent.question_engine import select_next_question
from app.agent.validator import apply_patch


def test_does_not_reask_known_amount_bank_date_method():
    g = Grievance()
    apply_patch(
        g,
        {
            "incident.description": "UPI se paise gaye",
            "incident.fraud_category": FraudType.UPI_FRAUD,
            "financial_loss.occurred": True,
            "financial_loss.amount": 50000,
            "incident.date": "today",
            "transaction.method": "UPI",
            "transaction.bank": "SBI",
        },
    )
    field, question = select_next_question(g, set(), "hi")
    assert field not in {
        "financial_loss.amount",
        "transaction.bank",
        "incident.date",
        "transaction.method",
        "incident.description",
        "incident.fraud_category",
        "financial_loss.occurred",
    }
    if question:
        q = question.lower()
        assert "kitna paisa" not in q
        assert "how much" not in q
