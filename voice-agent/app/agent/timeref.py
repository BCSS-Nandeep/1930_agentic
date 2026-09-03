"""Relative-date resolution for grievance intake. Leaf module — no agent imports.

Two rules this module exists to enforce:

1. "aaj" / "kal" resolve against the caller's LOCAL date (IST), never UTC. A call
   at 02:00 IST is still "today" in Uttarakhand while UTC is already yesterday.
2. The date the money left is NOT the date the victim noticed it. "kal paisa gaya
   aur aaj pata chala" must yield incident=yesterday, discovered=today — the
   discovery date must never overwrite the incident date.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

# Uttarakhand / India Standard Time. Callers are local; UTC is only storage.
IST = timezone(timedelta(hours=5, minutes=30))
LOCAL_TZ_NAME = "Asia/Kolkata"


def local_now(reference: str | None = None) -> datetime:
    """Local wall-clock time. ``reference`` is an ISO instant (e.g. call start)."""
    if reference:
        try:
            parsed = datetime.fromisoformat(reference.replace("Z", "+00:00"))
        except ValueError:
            parsed = datetime.now(timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(IST)
    return datetime.now(timezone.utc).astimezone(IST)


def local_today(reference: str | None = None) -> date:
    return local_now(reference).date()


# Devanagari combining marks (matras, anusvara) are not \w characters, so \b
# cannot delimit words like "परसों". Bound on "no adjacent Devanagari" instead —
# that still stops "कल" from matching inside "निकल".
_DEV = r"ऀ-ॿ"


def _boundary(*alternatives: str) -> str:
    """One alternation where Roman words use \\b and Devanagari uses script edges."""
    parts: list[str] = []
    for alt in alternatives:
        if re.search(f"[{_DEV}]", alt):
            parts.append(f"(?<![{_DEV}]){alt}(?![{_DEV}])")
        else:
            parts.append(rf"\b(?:{alt})\b")
    return "|".join(parts)


# (pattern, days_back, approximate). Order matters — most specific first.
_REL_PATTERNS: tuple[tuple[re.Pattern[str], int, bool], ...] = (
    (re.compile(_boundary("parso|parson|parsau", "परसों", "परसो"), re.I), 2, False),
    (re.compile(_boundary("do din pehle|do din pahle|two days ago|2 din pehle", "दो दिन पहले"), re.I), 2, False),
    (re.compile(_boundary("teen din pehle|three days ago|3 din pehle", "तीन दिन पहले"), re.I), 3, False),
    (re.compile(_boundary("pichle hafte|last week|hafte pehle", "पिछले हफ्ते", "हफ्ते पहले"), re.I), 7, True),
    (re.compile(_boundary("kal raat|last night", "कल रात", "बीती रात"), re.I), 1, False),
    (re.compile(_boundary("kal|yesterday", "कल", "बीते दिन"), re.I), 1, False),
    (re.compile(_boundary("aaj|today|abhi abhi|abhi|just now", "आज", "अभी"), re.I), 0, False),
)

# "N din pehle" with an explicit numeral.
_N_DAYS_RE = re.compile(r"\b(\d{1,2})\s*(?:din|दिन)\s*(?:pehle|pahle|पहले|ago)\b", re.I)

# The victim learned about it: noticed / was informed / found out.
DISCOVERY_CUE_RE = re.compile(
    r"(pata chal|pata lag|pata pad|pta chal|maloom hua|malum hua|"
    r"notice kiya|noticed|found out|came to know|got to know|informed|"
    r"पता चल|पता लग|पता पड़|मालूम हुआ|मालूम पड़|बताया|बता दिया|"
    r"जानकारी हुई|जानकारी मिली|देखा तो|पता चला)",
    re.I,
)

# Max characters between a date word and a discovery cue for them to be one clause.
_BIND_WINDOW = 30


@dataclass(frozen=True)
class DateReading:
    """Resolved dates for one utterance. ``None`` means the victim did not say."""

    incident_date: str | None = None
    discovered_date: str | None = None
    incident_approximate: bool = False
    discovered_approximate: bool = False
    night: bool = False


def _find_relative_dates(text: str) -> list[tuple[int, int, int, bool]]:
    """Return ``(start, end, days_back, approximate)`` for every relative date word."""
    found: list[tuple[int, int, int, bool]] = []
    claimed: list[tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(start < c_end and end > c_start for c_start, c_end in claimed)

    for m in _N_DAYS_RE.finditer(text):
        try:
            days = int(m.group(1))
        except ValueError:
            continue
        if 0 <= days <= 365:
            found.append((m.start(), m.end(), days, days > 7))
            claimed.append((m.start(), m.end()))

    for pattern, days, approx in _REL_PATTERNS:
        for m in pattern.finditer(text):
            if _overlaps(m.start(), m.end()):
                continue
            found.append((m.start(), m.end(), days, approx))
            claimed.append((m.start(), m.end()))

    found.sort(key=lambda item: item[0])
    return found


def has_relative_date(text: str) -> bool:
    """True when the utterance carries a date word ("kal", "आज", "parson")."""
    return bool(_find_relative_dates(text or ""))


def _distance(span: tuple[int, int], cue_start: int) -> int:
    start, end = span
    if end <= cue_start:
        return cue_start - end
    if start >= cue_start:
        return start - cue_start
    return 0


def resolve_dates(text: str, today: date) -> DateReading:
    """Split relative dates into incident vs discovery using clause proximity.

    A date word binds to a discovery cue when it is the closest date to that cue
    within one clause; every other date word describes the incident itself.
    """
    matches = _find_relative_dates(text or "")
    if not matches:
        return DateReading()

    discovery_idx: set[int] = set()
    for cue in DISCOVERY_CUE_RE.finditer(text):
        best: int | None = None
        best_gap = _BIND_WINDOW + 1
        for i, (start, end, _days, _approx) in enumerate(matches):
            if i in discovery_idx:
                continue
            gap = _distance((start, end), cue.start())
            if gap < best_gap:
                best_gap = gap
                best = i
        if best is not None and best_gap <= _BIND_WINDOW:
            discovery_idx.add(best)

    incident: tuple[str, bool] | None = None
    discovered: tuple[str, bool] | None = None
    night = False
    for i, (start, end, days, approx) in enumerate(matches):
        iso = (today - timedelta(days=days)).isoformat()
        if i in discovery_idx:
            if discovered is None:
                discovered = (iso, approx)
        elif incident is None:
            incident = (iso, approx)
            night = bool(re.search(r"(kal raat|last night|कल रात|बीती रात)", text[start:end], re.I))

    return DateReading(
        incident_date=incident[0] if incident else None,
        discovered_date=discovered[0] if discovered else None,
        incident_approximate=incident[1] if incident else False,
        discovered_approximate=discovered[1] if discovered else False,
        night=night,
    )


def resolve_date_hint(hint: str, today: date) -> tuple[str | None, bool]:
    """Normalize a free-text LLM date hint ("kal", "2026-09-02") to an ISO date.

    Returns ``(iso_date, approximate)``. Unparseable hints return ``(None, False)``
    so raw words like "kal" are never stored as if they were a date.
    """
    raw = (hint or "").strip()
    if not raw:
        return None, False
    iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", raw)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3))).isoformat(), False
        except ValueError:
            return None, False
    reading = resolve_dates(raw, today)
    if reading.incident_date:
        return reading.incident_date, reading.incident_approximate
    if reading.discovered_date:
        return reading.discovered_date, reading.discovered_approximate
    return None, False


_MONTHS_EN = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_MONTHS_HI = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


def spoken_date(iso: str | None, today: date | None = None, language: str = "hi") -> str:
    """Human phrasing for a stored date: "kal", "aaj", or "2 September"."""
    if not iso:
        return ""
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", iso)
    if not m:
        return str(iso)
    try:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return str(iso)
    if today is not None:
        delta = (today - d).days
        if delta == 0:
            return "today" if language.startswith("en") else "aaj"
        if delta == 1:
            return "yesterday" if language.startswith("en") else "kal"
        if delta == 2:
            return "the day before yesterday" if language.startswith("en") else "parson"
    months = _MONTHS_EN if language.startswith("en") else _MONTHS_HI
    return f"{d.day} {months[d.month - 1]}"
