"""Resample PCM s16le between telephony 8 kHz and internal 16 kHz."""

from __future__ import annotations

import audioop


def resample(pcm16: bytes, src_rate: int, dst_rate: int) -> bytes:
    if src_rate == dst_rate:
        return pcm16
    converted, _ = audioop.ratecv(pcm16, 2, 1, src_rate, dst_rate, None)
    return converted
