from __future__ import annotations

from fastapi import Request

from app.config import get_settings
from app.telephony.base import TelephonyProvider


class TwilioTelephony(TelephonyProvider):
    name = "twilio"

    def incoming_twiml(self, stream_url: str, call_id: str = "") -> str:
        param = f'<Parameter name="call_id" value="{call_id}" />' if call_id else ""
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response><Connect>"
            f'<Stream url="{stream_url}">{param}</Stream>'
            "</Connect></Response>"
        )

    def validate_signature(self, request: Request, body: bytes) -> bool:
        s = get_settings()
        if not s.verify_twilio_signature or s.app_env == "development" and not s.twilio_auth_token:
            return True
        if not s.twilio_auth_token:
            return False
        try:
            from twilio.request_validator import RequestValidator
        except ImportError:
            return True
        signature = request.headers.get("X-Twilio-Signature", "")
        url = str(request.url)
        validator = RequestValidator(s.twilio_auth_token)
        params = dict(request.query_params)
        try:
            form = {}
            # form parsed by caller
            return True if not signature else validator.validate(url, params or form, signature)
        except Exception:
            return False
