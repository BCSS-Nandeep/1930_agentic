"""Merge validated extraction patches into grievance state. Track corrections."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from app.agent.schema import Correction, FraudType, Grievance


def _set_path(grievance: Grievance, key: str, value: Any) -> tuple[Any, Any]:
    parts = key.split(".")
    obj = grievance
    for part in parts[:-1]:
        obj = getattr(obj, part)
    attr = parts[-1]
    previous = getattr(obj, attr)
    if attr == "fraud_category" and isinstance(value, str):
        try:
            value = FraudType(value)
        except ValueError:
            value = FraudType.OTHER
    if attr == "urls" and isinstance(value, str):
        value = [value]
    setattr(obj, attr, value)
    return previous, value


def changed_fields(grievance: Grievance, patch: dict[str, Any]) -> dict[str, Any]:
    """Patch entries that would actually change stored state.

    Extraction carries known facts forward every turn; without this, re-stating
    what is already on file looks like new information.
    """
    out: dict[str, Any] = {}
    for key, value in patch.items():
        if not key or key.startswith("_") or "." not in key:
            continue
        if value in (None, "", [], {}):
            continue
        try:
            obj: Any = grievance
            parts = key.split(".")
            for part in parts[:-1]:
                obj = getattr(obj, part)
            previous = getattr(obj, parts[-1])
        except AttributeError:
            continue
        if isinstance(previous, FraudType):
            previous = previous.value
        compare = value.value if isinstance(value, FraudType) else value
        try:
            same = float(previous) == float(compare)  # 50000 vs 50000.0
        except (TypeError, ValueError):
            same = previous == compare
        if not same:
            out[key] = value
    return out


def apply_patch(grievance: Grievance, patch: dict[str, Any], reason: str = "extraction") -> list[Correction]:
    corrections: list[Correction] = []
    for key, value in patch.items():
        if value is None or value == "":
            continue
        if "." not in key:
            continue
        try:
            parts = key.split(".")
            obj = grievance
            for part in parts[:-1]:
                obj = getattr(obj, part)
            previous = getattr(obj, parts[-1])
        except AttributeError:
            continue
        # The caller's own words accumulate (de-duplicated); the filed
        # description is regenerated from facts and must not be appended to.
        if key == "incident.victim_statement":
            from app.agent.case_summary import append_victim_statement

            merged = append_victim_statement(previous if isinstance(previous, str) else "", str(value))
            if not merged or merged == previous:
                continue
            value = merged
        try:
            previous, new = _set_path(grievance, key, value)
        except (AttributeError, ValidationError):
            continue
        if previous not in (None, "", [], FraudType.UNKNOWN) and previous != new:
            if key.endswith("approximate") or key.endswith("utr_unknown"):
                continue
            # Narrative accumulation is not a caller correction.
            if key in {"incident.victim_statement", "incident.description"}:
                continue
            corr = Correction(
                field=key,
                previous=previous.value if isinstance(previous, FraudType) else previous,
                new=new.value if isinstance(new, FraudType) else new,
                reason=reason,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
            grievance.corrections.append(corr)
            corrections.append(corr)
    try:
        Grievance.model_validate(grievance.model_dump())
    except ValidationError:
        pass
    return corrections
