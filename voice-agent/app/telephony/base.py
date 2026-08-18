from __future__ import annotations

from abc import ABC, abstractmethod


class TelephonyProvider(ABC):
    name = "base"

    @abstractmethod
    def incoming_twiml(self, stream_url: str) -> str:
        raise NotImplementedError
