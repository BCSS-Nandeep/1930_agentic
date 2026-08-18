from __future__ import annotations

from abc import ABC, abstractmethod


class STTProvider(ABC):
    name = "base"

    @abstractmethod
    async def transcribe(self, pcm16_16k: bytes, language: str | None = None) -> str:
        raise NotImplementedError
