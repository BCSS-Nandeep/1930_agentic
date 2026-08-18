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
        if key == "incident.description" and isinstance(previous, str) and previous:
            incoming = str(value).strip()
            if incoming and incoming not in previous:
                value = (previous + " " + incoming).strip()
            else:
                continue
        try:
            previous, new = _set_path(grievance, key, value)
        except (AttributeError, ValidationError):
            continue
        if previous not in (None, "", [], FraudType.UNKNOWN) and previous != new:
            if key.endswith("approximate") or key.endswith("utr_unknown"):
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
