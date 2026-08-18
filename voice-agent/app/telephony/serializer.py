"""Twilio Media Stream JSON helpers. Prefer Pipecat TwilioFrameSerializer when installed."""

from __future__ import annotations

import json

from app.audio.codec import decode_mulaw_b64, encode_mulaw_b64
from app.audio.resampler import resample
from app.config import get_settings


def parse_event(message: str) -> dict:
    return json.loads(message)


def media_to_pcm16k(payload_b64: str) -> bytes:
    s = get_settings()
    pcm8 = decode_mulaw_b64(payload_b64)
    return resample(pcm8, s.telephony_sample_rate, s.internal_sample_rate)


def pcm16k_to_media(pcm16k: bytes) -> str:
    s = get_settings()
    pcm8 = resample(pcm16k, s.internal_sample_rate, s.telephony_sample_rate)
    return encode_mulaw_b64(pcm8)


def outbound_media(stream_sid: str, payload_b64: str) -> str:
    return json.dumps({"event": "media", "streamSid": stream_sid, "media": {"payload": payload_b64}})


def clear_audio(stream_sid: str) -> str:
    return json.dumps({"event": "clear", "streamSid": stream_sid})
