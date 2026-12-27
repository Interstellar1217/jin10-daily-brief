from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

CALENDAR_PATH = Path(__file__).with_name("market_holidays.json")


class CalendarError(RuntimeError):
    """休市日历缺失或无法读取。"""


@lru_cache(maxsize=1)
def _load(path: str = str(CALENDAR_PATH)) -> dict[str, set[date]]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        years = payload["years"]
        return {str(year): {date.fromisoformat(day) for day in days} for year, days in years.items()}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CalendarError(f"读取休市日历失败：{path}") from exc


def is_trading_day(day: date) -> bool:
    """沪深交易所口径：周一至周五，剔除法定节假日；调休上班的周末仍休市。"""
    table = _load()
    year = str(day.year)
    if year not in table:
        raise CalendarError(f"休市日历缺少 {year} 年，请先更新 {CALENDAR_PATH.name}")
    if day.weekday() >= 5:
        return False
    return day not in table[year]
