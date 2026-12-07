"""Preserve calendar dates and explicit clocks from Czech official call pages."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo


PRAGUE = ZoneInfo("Europe/Prague")
_CZECH_DATE = re.compile(
    r"(?P<day>\d{1,2})\.\s*(?P<month>\d{1,2})\.\s*(?P<year>\d{4})"
    r"(?:(?:\s*,\s*|\s+)(?P<clock>\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?)"
    r"\s*(?P<offset>Z|[+-]\d{2}:?\d{2})?(?:\s*hod\.?)?)?",
    re.I,
)
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_ISO_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"
)


def czech_source_date(value: str | None) -> str | None:
    """Return a date or an absolute timestamp; never synthesize a published clock."""
    if not value:
        return None
    text = " ".join(value.split())
    try:
        if _ISO_DATE.fullmatch(text):
            return date.fromisoformat(text).isoformat()
        match = _CZECH_DATE.fullmatch(text)
        if match:
            day = date(int(match["year"]), int(match["month"]), int(match["day"]))
            if not match["clock"]:
                return day.isoformat()
            hours, remainder = match["clock"].split(":", 1)
            text = f"{day.isoformat()}T{int(hours):02}:{remainder}{match['offset'] or ''}"
        elif not _ISO_TIMESTAMP.fullmatch(text):
            return None

        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            # Keep the explicit offset and subsecond digits supplied by the source.
            return re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text.replace(" ", "T").replace(",", "."))
        local = parsed.replace(tzinfo=PRAGUE)
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            # A local timestamp in a DST gap/overlap needs an explicit offset.
            return None
        utc = local.astimezone(timezone.utc)
        fraction = re.search(r"[.,](\d+)$", text)
        return utc.strftime("%Y-%m-%dT%H:%M:%S") + (("." + fraction[1]) if fraction else "") + "+00:00"
    except ValueError:
        return None


def comparison_instant(value: str | None, *, closing: bool = False) -> datetime | None:
    """Bounds for internal comparisons only. Catalogue values retain their own precision."""
    if value is None:
        return None
    if len(value) == 10:
        return datetime.combine(date.fromisoformat(value), time.max if closing else time.min, PRAGUE)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
