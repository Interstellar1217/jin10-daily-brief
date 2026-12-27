from __future__ import annotations

from datetime import date

import pytest

from brief.calendar import CalendarError, is_trading_day


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 12, 25), True),
        (date(2026, 12, 28), True),
        (date(2026, 12, 26), False),
        (date(2026, 10, 1), False),
        (date(2026, 10, 8), True),
        (date(2026, 9, 25), False),
        (date(2026, 1, 4), False),
        (date(2027, 1, 4), True),
        (date(2027, 2, 8), False),
        (date(2027, 9, 15), False),
        (date(2027, 10, 8), True),
    ],
)
def test_is_trading_day(day, expected):
    assert is_trading_day(day) is expected


def test_unknown_year_fails_closed():
    with pytest.raises(CalendarError, match="2028"):
        is_trading_day(date(2028, 1, 3))
