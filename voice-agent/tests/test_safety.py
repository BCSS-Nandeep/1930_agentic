from app.agent.safety import contains_secret, mask_secrets


def test_otp_detected_and_redacted():
    text = "Mera OTP 123456 hai"
    assert contains_secret(text)
    assert "123456" not in mask_secrets(text)


def test_cvv_detected():
    assert contains_secret("my cvv is 123")


def test_normal_amount_not_secret():
    assert not contains_secret("Mere account se 50000 rupaye chale gaye.")
