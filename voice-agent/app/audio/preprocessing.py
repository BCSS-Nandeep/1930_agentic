from __future__ import annotations

import audioop


def rms(pcm16: bytes) -> int:
    if not pcm16:
        return 0
    return audioop.rms(pcm16, 2)


def is_speech_energy(pcm16: bytes, threshold: int = 400) -> bool:
    return rms(pcm16) >= threshold
