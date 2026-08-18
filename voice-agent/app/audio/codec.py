"""μ-law (G.711) encode/decode for Twilio Media Streams."""

from __future__ import annotations

import audioop
import base64


def decode_mulaw_b64(payload: str) -> bytes:
    raw = base64.b64decode(payload)
    return audioop.ulaw2lin(raw, 2)


def encode_mulaw_b64(pcm16: bytes) -> str:
    ulaw = audioop.lin2ulaw(pcm16, 2)
    return base64.b64encode(ulaw).decode("ascii")
