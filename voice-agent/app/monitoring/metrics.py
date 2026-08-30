from __future__ import annotations

from dataclasses import dataclass, field


def _percentile(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    ordered = sorted(xs)
    if len(ordered) == 1:
        return round(ordered[0], 1)
    k = (len(ordered) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(ordered) - 1)
    if f == c:
        return round(ordered[f], 1)
    return round(ordered[f] + (ordered[c] - ordered[f]) * (k - f), 1)


def _pct_block(xs: list[float]) -> dict[str, float | None]:
    return {
        "count": len(xs),
        "avg": round(sum(xs) / len(xs), 1) if xs else None,
        "p50": _percentile(xs, 50),
        "p75": _percentile(xs, 75),
        "p90": _percentile(xs, 90),
        "p95": _percentile(xs, 95),
        "p99": _percentile(xs, 99),
    }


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
    e2e_voice_ms: list[float] = field(default_factory=list)
    call_duration_s: list[float] = field(default_factory=list)
    stage_ms: dict[str, list[float]] = field(default_factory=dict)

    def observe_stt(self, ms: float) -> None:
        self.stt_ms.append(ms)

    def observe_llm(self, ms: float) -> None:
        self.llm_ms.append(ms)

    def observe_tts(self, ms: float) -> None:
        self.tts_ms.append(ms)

    def observe_turn(self, ms: float) -> None:
        self.turn_ms.append(ms)

    def observe_e2e_voice(self, ms: float) -> None:
        self.e2e_voice_ms.append(ms)

    def observe_stage(self, component: str, ms: float) -> None:
        self.stage_ms.setdefault(component, []).append(ms)

    def _avg(self, xs: list[float]) -> float | None:
        return round(sum(xs) / len(xs), 1) if xs else None

    def snapshot(self) -> dict:
        stages = {name: _pct_block(vals[-500:]) for name, vals in self.stage_ms.items()}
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
            "stt": _pct_block(self.stt_ms[-500:]),
            "llm": _pct_block(self.llm_ms[-500:]),
            "tts": _pct_block(self.tts_ms[-500:]),
            "turn": _pct_block(self.turn_ms[-500:]),
            "e2e_voice_user_stop_to_first_audio": _pct_block(self.e2e_voice_ms[-500:]),
            "stages": stages,
        }


metrics = Metrics()
