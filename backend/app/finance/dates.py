"""The one place that answers "what is the latest date the server accepts" (C6, C31 to C33).

A transaction date and a wallet's opening date are plain calendar dates, stored as entered.
The server does not know the user's time zone, so it accepts a date up to the current
calendar date in ``Pacific/Kiritimati`` (UTC+14): the first zone to reach each date, so no
user's "today" is ever refused.

The offset is a constant, not a lookup in the operating system's time zone data (T1): the
Line Islands have been at UTC+14 without daylight saving time since 1995, and a machine
without zone data (Windows, a slim container) must give the same answer. The clock is a
parameter, so tests set the time and never read the machine's clock or zone.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Final

from fastapi import Depends

from app.errors import Problem

KIRITIMATI_UTC_OFFSET: Final = timedelta(hours=14)

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def latest_accepted_date(clock: Clock = utc_now) -> date:
    """The current calendar date in ``Pacific/Kiritimati``."""
    now = clock()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("the clock must return a time with a zone")
    return (now.astimezone(UTC) + KIRITIMATI_UTC_OFFSET).date()


def future_date(latest: date) -> Problem:
    return Problem(
        422,
        "future-date",
        "This date is in the future",
        f"The latest date accepted is {latest.isoformat()}.",
        extensions={"latest_accepted_date": latest.isoformat()},
    )


def require_not_future(value: date, latest: date) -> None:
    if value > latest:
        raise future_date(latest)


def _latest_accepted_date() -> date:
    return latest_accepted_date()


# A route takes the limit once per request; tests override ``_latest_accepted_date``.
LatestAcceptedDate = Annotated[date, Depends(_latest_accepted_date)]
