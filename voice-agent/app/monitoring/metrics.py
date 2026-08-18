from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Metrics:
    calls_total: int = 0
    calls_completed: int = 0
    calls_failed: int = 0
    stt_errors: int = 0
    llm_errors: int = 0
    tts_errors: int = 0
    stt_ms: list[float] = field(default_factory=list)
    llm_ms: list[float] = field(default_factory=list)
    tts_ms: list[float] = field(default_factory=list)
    turn_ms: list[float] = field(default_factory=list)
    call_duration_s: list[float] = field(default_factory=list)

    def observe_stt(self, ms: float) -> None:
        self.stt_ms.append(ms)

    def observe_llm(self, ms: float) -> None:
        self.llm_ms.append(ms)

    def observe_tts(self, ms: float) -> None:
        self.tts_ms.append(ms)

    def observe_turn(self, ms: float) -> None:
        self.turn_ms.append(ms)

    def _avg(self, xs: list[float]) -> float | None:
        return round(sum(xs) / len(xs), 1) if xs else None

    def snapshot(self) -> dict:
        return {
            "calls_total": self.calls_total,
            "calls_completed": self.calls_completed,
            "calls_failed": self.calls_failed,
            "stt_errors": self.stt_errors,
            "llm_errors": self.llm_errors,
            "tts_errors": self.tts_errors,
            "average_stt_latency_ms": self._avg(self.stt_ms),
            "average_llm_latency_ms": self._avg(self.llm_ms),
            "average_tts_latency_ms": self._avg(self.tts_ms),
            "average_turn_latency_ms": self._avg(self.turn_ms),
            "average_call_duration_s": self._avg(self.call_duration_s),
        }


metrics = Metrics()
