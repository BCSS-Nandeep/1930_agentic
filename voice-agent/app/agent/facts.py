"""Fact-level status. Application owns transitions; LLM may only propose values."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class FactStatus(str, Enum):
    UNKNOWN = "unknown"
    INFERRED = "inferred"
    PROVIDED = "provided"
    CONFIRMED = "confirmed"
    CORRECTED = "corrected"
    NOT_AVAILABLE = "not_available"
    NOT_APPLICABLE = "not_applicable"


_ALLOWED: dict[FactStatus, frozenset[FactStatus]] = {
    FactStatus.UNKNOWN: frozenset(
        {
            FactStatus.INFERRED,
            FactStatus.PROVIDED,
            FactStatus.NOT_AVAILABLE,
            FactStatus.NOT_APPLICABLE,
        }
    ),
    FactStatus.INFERRED: frozenset(
        {
            FactStatus.PROVIDED,
            FactStatus.CONFIRMED,
            FactStatus.NOT_AVAILABLE,
            FactStatus.CORRECTED,
        }
    ),
    FactStatus.PROVIDED: frozenset(
        {FactStatus.CONFIRMED, FactStatus.CORRECTED, FactStatus.NOT_AVAILABLE}
    ),
    FactStatus.CORRECTED: frozenset({FactStatus.CONFIRMED, FactStatus.CORRECTED}),
    FactStatus.CONFIRMED: frozenset({FactStatus.CORRECTED}),
    FactStatus.NOT_AVAILABLE: frozenset({FactStatus.PROVIDED, FactStatus.CORRECTED}),
    FactStatus.NOT_APPLICABLE: frozenset({FactStatus.PROVIDED}),
}


class FactRecord(BaseModel):
    key: str
    value: Any = None
    status: FactStatus = FactStatus.UNKNOWN
    confidence: float = 0.0
    source: str = "victim"


class FactMemory(BaseModel):
    records: dict[str, FactRecord] = Field(default_factory=dict)

    def get(self, key: str) -> FactRecord:
        if key not in self.records:
            self.records[key] = FactRecord(key=key)
        return self.records[key]

    def is_known(self, key: str) -> bool:
        st = self.get(key).status
        return st in {
            FactStatus.PROVIDED,
            FactStatus.CONFIRMED,
            FactStatus.CORRECTED,
            FactStatus.NOT_AVAILABLE,
            FactStatus.NOT_APPLICABLE,
        }

    def commit(
        self,
        key: str,
        value: Any,
        status: FactStatus = FactStatus.PROVIDED,
        confidence: float = 0.9,
        source: str = "victim",
    ) -> bool:
        rec = self.get(key)
        if rec.status != FactStatus.UNKNOWN and rec.status not in _ALLOWED.get(rec.status, frozenset()):
            pass
        if rec.status != status and status not in _ALLOWED.get(rec.status, frozenset()) and rec.status != FactStatus.UNKNOWN:
            if rec.status == status:
                rec.value = value
                return True
            if rec.status in {FactStatus.PROVIDED, FactStatus.INFERRED} and status == FactStatus.CORRECTED:
                rec.value = value
                rec.status = FactStatus.CORRECTED
                rec.confidence = confidence
                rec.source = source
                return True
            if rec.status == FactStatus.UNKNOWN:
                rec.value = value
                rec.status = status
                rec.confidence = confidence
                rec.source = source
                return True
            return False
        rec.value = value
        rec.status = status
        rec.confidence = confidence
        rec.source = source
        return True

    def dump(self) -> dict[str, dict[str, Any]]:
        return {
            k: {"value": r.value, "status": r.status.value, "confidence": r.confidence}
            for k, r in self.records.items()
            if r.status != FactStatus.UNKNOWN
        }
