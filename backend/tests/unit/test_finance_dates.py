"""The server's date limit (C6, C31 to C33): one helper, with the clock as a parameter.

No test here reads the machine's clock or its time zone data.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from app.errors import Problem
from app.finance import dates


def _at(moment: datetime) -> date:
    return dates.latest_accepted_date(lambda: moment)


@pytest.mark.parametrize(
    ("utc", "expected"),
    [
        # Before 10:00 UTC Kiritimati is on the same date; from 10:00 it is a day ahead.
        (datetime(2027, 1, 2, 0, 0, tzinfo=UTC), date(2027, 1, 2)),
        (datetime(2027, 1, 2, 9, 59, 59, tzinfo=UTC), date(2027, 1, 2)),
        (datetime(2027, 1, 2, 10, 0, tzinfo=UTC), date(2027, 1, 3)),
        (datetime(2027, 1, 2, 23, 59, 59, tzinfo=UTC), date(2027, 1, 3)),
        # Year and leap-day boundaries.
        (datetime(2026, 12, 31, 10, 0, tzinfo=UTC), date(2027, 1, 1)),
        (datetime(2028, 2, 28, 10, 0, tzinfo=UTC), date(2028, 2, 29)),
        # Northern summer: Kiritimati has no daylight saving time.
        (datetime(2027, 7, 1, 9, 59, tzinfo=UTC), date(2027, 7, 1)),
        (datetime(2027, 7, 1, 10, 0, tzinfo=UTC), date(2027, 7, 2)),
    ],
)
def test_the_limit_is_the_current_date_in_kiritimati(utc: datetime, expected: date) -> None:
    assert _at(utc) == expected


def test_the_clocks_own_zone_does_not_change_the_answer() -> None:
    moment = datetime(2027, 1, 2, 10, 0, tzinfo=UTC)
    for hours in (-12, -5, 0, 5.5, 14):
        local = moment.astimezone(timezone(timedelta(hours=hours)))
        assert _at(local) == date(2027, 1, 3), hours


def test_no_users_today_is_ever_after_the_limit() -> None:
    moment = datetime(2027, 3, 14, 15, 9, tzinfo=UTC)
    for minutes in range(-12 * 60, 14 * 60 + 1, 15):  # every offset in use
        local_today = moment.astimezone(timezone(timedelta(minutes=minutes))).date()
        assert local_today <= _at(moment)


def test_a_clock_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="zone"):
        dates.latest_accepted_date(lambda: datetime(2027, 1, 2, 10, 0))


def test_the_default_clock_is_utc_and_needs_no_zone_data() -> None:
    assert dates.utc_now().tzinfo is UTC
    assert timedelta(hours=14) == dates.KIRITIMATI_UTC_OFFSET
    today = dates.latest_accepted_date()
    assert today in (dates.utc_now().date(), dates.utc_now().date() + timedelta(days=1))


def test_a_later_date_is_refused_with_the_latest_accepted_one() -> None:
    limit = date(2027, 1, 3)
    dates.require_not_future(limit, limit)
    dates.require_not_future(date(1999, 1, 1), limit)
    with pytest.raises(Problem) as caught:
        dates.require_not_future(date(2027, 1, 4), limit)
    assert caught.value.body() == {
        "type": "urn:pebble:problem:future-date",
        "title": "This date is in the future",
        "status": 422,
        "detail": "The latest date accepted is 2027-01-03.",
        "latest_accepted_date": "2027-01-03",
    }
