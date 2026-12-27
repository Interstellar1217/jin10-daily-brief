from __future__ import annotations

import time as time_module
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import requests

FLASH_CHANNEL = "-8200"
MAX_PAGES = 120
REQUEST_RETRIES = 2
RETRY_DELAY = 1.0

MORNING_KEYWORD = "每日期货市场要闻速递"
EVENING_KEYWORDS = ("每日全球大宗商品市场要闻速递", "每日全球外汇市场要闻速递")
FOCUS_KEYWORD = "今日重点关注的财经数据与事件"


class FlashAPIError(RuntimeError):
    """快讯接口请求失败或返回结构异常。"""


@dataclass(frozen=True)
class FlashItem:
    id: str
    time: datetime
    title: str
    content: str
    locked: bool

    @classmethod
    def from_raw(cls, raw: dict, tz) -> FlashItem:
        try:
            item_id = str(raw["id"])
            published = datetime.strptime(raw["time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=tz)
        except (KeyError, TypeError, ValueError) as exc:
            raise FlashAPIError(f"快讯条目缺字段或时间格式异常：{raw!r:.200}") from exc
        data = raw.get("data") or {}
        if not isinstance(data, dict):
            raise FlashAPIError("快讯条目 data 字段不是对象")
        exclusive_raw = data.get("exclusive_to")
        exclusive = set(exclusive_raw) if isinstance(exclusive_raw, list) else set()
        locked = bool(data.get("lock")) or bool({"plus", "vip"} & exclusive)
        return cls(
            id=item_id,
            time=published,
            title=str(data.get("title") or ""),
            content=str(data.get("content") or ""),
            locked=locked,
        )


@dataclass(frozen=True)
class Slot:
    name: str
    header: str
    keywords: tuple[str, ...]
    include_focus: bool


SLOTS: dict[str, Slot] = {
    "morning": Slot("morning", "期货要闻", (MORNING_KEYWORD,), True),
    "evening": Slot("evening", "大宗商品与外汇要闻", EVENING_KEYWORDS, False),
}


def find_digest(items: dict[str, FlashItem], keyword: str, day: date) -> FlashItem | None:
    day_text = day.isoformat()
    candidates = [
        item
        for item in items.values()
        if not item.locked and item.content and keyword in item.title and day_text in item.title
    ]
    return max(candidates, key=lambda item: item.time) if candidates else None


def find_focus(items: dict[str, FlashItem], day: date) -> FlashItem | None:
    candidates = [
        item
        for item in items.values()
        if not item.locked and item.content and item.time.date() == day and FOCUS_KEYWORD in (item.title + item.content[:100])
    ]
    return max(candidates, key=lambda item: item.time) if candidates else None


def missing_keywords(slot: Slot, items: dict[str, FlashItem], day: date) -> list[str]:
    return [keyword for keyword in slot.keywords if find_digest(items, keyword, day) is None]


class FlashClient:
    def __init__(self, tz, base_url: str = "https://flash-api.jin10.com", timeout: float = 20.0, session=None):
        self.tz = tz
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.headers = {
            "x-app-id": "bVBF4FyRTn5NJF5n",
            "x-version": "1.0.0",
            "User-Agent": "jin10-daily-brief/1.0",
        }

    def fetch_page(self, max_time: datetime) -> list[FlashItem]:
        url = f"{self.base_url}/get_flash_list"
        params = {
            "channel": FLASH_CHANNEL,
            "vip": "1",
            "max_time": max_time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        for attempt in range(REQUEST_RETRIES + 1):
            try:
                response = self.session.get(url, params=params, headers=self.headers, timeout=self.timeout)
            except requests.RequestException as exc:
                if attempt < REQUEST_RETRIES:
                    time_module.sleep(RETRY_DELAY * (attempt + 1))
                    continue
                raise FlashAPIError(f"快讯接口请求失败：{type(exc).__name__}") from exc
            if response.status_code >= 500 and attempt < REQUEST_RETRIES:
                time_module.sleep(RETRY_DELAY * (attempt + 1))
                continue
            if response.status_code != 200:
                raise FlashAPIError(f"快讯接口返回 HTTP {response.status_code}")
            try:
                payload = response.json()
            except ValueError as exc:
                raise FlashAPIError("快讯接口返回非 JSON") from exc
            if not isinstance(payload, dict) or payload.get("status") not in (200, "200"):
                message = payload.get("message") if isinstance(payload, dict) else None
                raise FlashAPIError(f"快讯接口返回异常：status={payload.get('status') if isinstance(payload, dict) else None} {message or ''}".strip())
            rows = payload.get("data")
            if not isinstance(rows, list):
                raise FlashAPIError("快讯接口 data 字段不是数组")
            return [FlashItem.from_raw(row, self.tz) for row in rows]
        raise FlashAPIError("快讯接口重试耗尽")

    def _scan(
        self,
        lower: datetime,
        upper: datetime,
        should_stop: Callable[[dict[str, FlashItem]], bool] | None = None,
    ) -> tuple[dict[str, FlashItem], bool]:
        seen: dict[str, FlashItem] = {}
        cursor = upper
        reached_lower = False
        for _ in range(MAX_PAGES):
            page = self.fetch_page(cursor)
            if not page:
                reached_lower = True
                break
            for item in page:
                if lower <= item.time <= upper:
                    seen.setdefault(item.id, item)
            oldest = min(item.time for item in page)
            if oldest <= lower:
                reached_lower = True
                break
            if should_stop and should_stop(seen):
                break
            cursor = oldest - timedelta(seconds=1) if oldest >= cursor else oldest
        return seen, reached_lower

    def fetch_day(
        self,
        day: date,
        upper: datetime,
        should_stop: Callable[[dict[str, FlashItem]], bool] | None = None,
    ) -> tuple[dict[str, FlashItem], bool]:
        lower = datetime.combine(day, datetime.min.time(), tzinfo=self.tz)
        cap = datetime.combine(day, datetime.max.time().replace(microsecond=0), tzinfo=self.tz)
        return self._scan(lower, min(upper, cap), should_stop=should_stop)

    def fetch_newer(self, after: datetime, upper: datetime) -> dict[str, FlashItem]:
        seen, _ = self._scan(after + timedelta(seconds=1), upper)
        return seen
