from app.agent.extraction import heuristic_extract
from app.agent.schema import FraudType


def test_extract_kal_raat_sbi_gpay_25k():
    text = "Kal raat करीब दस बजे mere SBI account se Google Pay ke through 25 hazaar rupaye transfer ho gaye."
    patch = heuristic_extract(text, "2026-08-18T10:00:00+00:00")
    assert patch.get("financial_loss.amount") == 25000
    assert patch.get("transaction.bank") == "SBI"
    assert patch.get("transaction.payment_platform") == "Google Pay"
    assert patch.get("transaction.method") == "UPI"
    assert patch.get("incident.fraud_category") == FraudType.UPI_FRAUD
    assert patch.get("incident.date") == "2026-08-17"
    assert "22:00" in (patch.get("incident.time") or "")


def test_extract_pachaas_hazaar_upi():
    patch = heuristic_extract("Mere account se pachaas hazaar rupaye UPI se chale gaye.", "2026-08-18T10:00:00+00:00")
    assert patch.get("financial_loss.amount") == 50000
    assert patch.get("transaction.method") == "UPI"


def test_extract_range_amount():
    patch = heuristic_extract("40 ya 45 hazaar ke aas paas.", "2026-08-18T10:00:00+00:00")
    assert patch.get("financial_loss.amount_min") == 40000
    assert patch.get("financial_loss.amount_max") == 45000
    assert patch.get("financial_loss.approximate") is True


def test_no_loss_attempt():
    patch = heuristic_extract("Mujhe scam karne ki koshish hui lekin maine paise nahi bheje.", "2026-08-18T10:00:00+00:00")
    assert patch.get("financial_loss.occurred") is False
