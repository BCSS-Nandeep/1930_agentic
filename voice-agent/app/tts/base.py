from __future__ import annotations

from abc import ABC, abstractmethod


class TTSProvider(ABC):
    name = "base"

    @abstractmethod
    async def synthesize(self, text: str) -> bytes:
        """Return PCM s16le mono 16 kHz."""
        raise NotImplementedError
