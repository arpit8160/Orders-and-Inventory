"""
Easy date/time input for workshops.

Accepted (timezone optional; without one, APP_TIMEZONE is used, default IST):
    2026-11-20 10:00
    2026-11-20T10:00
    20-11-2026 10:00
    20/11/2026 10:00
    20-11-2026 10:00 AM      (12-hour clock, AM/PM in any case)
    2026-11-20T10:00:00+05:30  (full ISO 8601 still works)
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import settings


FORMATS = [
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %I:%M %p",
    "%d-%m-%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %I:%M %p",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %I:%M %p",
]

FORMAT_HELP = (
    "Use a date and time like '2026-11-20 10:00', '20-11-2026 10:00' "
    "or '20/11/2026 10:00 AM'"
)


def app_timezone() -> ZoneInfo:
    return ZoneInfo(settings.APP_TIMEZONE)


def parse_datetime_input(value):
    """Turn user input into a timezone-aware datetime."""

    if value is None:
        return None

    if isinstance(value, datetime):
        parsed = value

    elif isinstance(value, str):

        text = " ".join(value.strip().split())

        try:
            parsed = datetime.fromisoformat(text)

        except ValueError:

            for fmt in FORMATS:
                try:
                    parsed = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            else:
                raise ValueError(FORMAT_HELP)

    else:
        raise ValueError(FORMAT_HELP)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=app_timezone())

    return parsed


def to_app_timezone(value: datetime | None) -> datetime | None:
    """Show a stored (UTC) time in the app's timezone."""

    if value is None:
        return None

    return value.astimezone(app_timezone())
