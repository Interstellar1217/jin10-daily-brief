from __future__ import annotations

from datetime import date, datetime

import pytest
import requests

from brief.api import (
    EVENING_KEYWORDS,
    MORNING_KEYWORD,
    SLOTS,
    FlashAPIError,
    FlashClient,
    find_digest,
    find_focus,
    missing_keywords,
)
from tests.conftest import TZ


class FakeResponse:
    def __init__(self, status_code=200, payload=None, json_error=False):
        self.status_code = status_code
        self.payload = payload
        self.json_error = json_error

    def json(self):
        if self.json_error:
            raise ValueError("not json")
        return self.payload


class FakeSession:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers, "timeout": timeout})
        result = self.handler(params)
        if isinstance(result, Exception):
            raise result
        return result


def raw(item_id, time_text, title="", content="", lock=False, exclusive=None):
    data = {"title": title, "content": content}
    if lock:
        data["lock"] = True
    if exclusive:
        data["exclusive_to"] = exclusive
    return {"id": item_id, "time": time_text, "data": data}


def page(*items):
    return FakeResponse(payload={"status": 200, "message": "OK", "data": list(items)})


def test_fetch_page_sends_expected_request(tz):
    session = FakeSession(
        lambda params: page(raw("1", "2026-12-25 08:15:12", title="每日期货市场要闻速递（2026-12-25）", content="<b>甲</b>"))
    )
    client = FlashClient(tz, base_url="https://flash-api.test/", timeout=7, session=session)
    items = client.fetch_page(datetime(2026, 12, 25, 9, 0, 0, tzinfo=TZ))
    assert len(items) == 1
    assert items[0].title == "每日期货市场要闻速递（2026-12-25）"
    assert items[0].time == datetime(2026, 12, 25, 8, 15, 12, tzinfo=TZ)
    assert not items[0].locked
    call = session.calls[0]
    assert call["url"] == "https://flash-api.test/get_flash_list"
    assert call["params"] == {"channel": "-8200", "vip": "1", "max_time": "2026-12-25 09:00:00"}
    assert call["headers"]["x-app-id"] == "bVBF4FyRTn5NJF5n"
    assert call["timeout"] == 7


def test_pagination_dedupes_boundary_and_reaches_day_start(tz):
    upper = datetime(2026, 12, 25, 9, 0, 0, tzinfo=TZ)

    def handler(params):
        if params["max_time"] == "2026-12-25 09:00:00":
            return page(
                raw("a", "2026-12-25 08:55:00", content="a"),
                raw("b", "2026-12-25 08:15:12", title="每日期货市场要闻速递（2026-12-25）", content="b"),
                raw("c", "2026-12-25 08:10:00", content="c"),
            )
        if params["max_time"] == "2026-12-25 08:10:00":
            return page(
                raw("c", "2026-12-25 08:10:00", content="c"),
                raw("d", "2026-12-25 08:00:00", content="d"),
                raw("e", "2026-12-25 00:00:00", content="focus"),
            )
        raise AssertionError(f"unexpected cursor {params['max_time']}")

    session = FakeSession(handler)
    client = FlashClient(TZ, session=session)
    items, reached_start = client.fetch_day(date(2026, 12, 25), upper)
    assert reached_start
    assert set(items) == {"a", "b", "c", "d", "e"}
    assert [call["params"]["max_time"] for call in session.calls] == ["2026-12-25 09:00:00", "2026-12-25 08:10:00"]


def test_pagination_stops_when_target_found(tz):
    upper = datetime(2026, 12, 25, 9, 0, 0, tzinfo=TZ)
    session = FakeSession(
        lambda params: page(raw("b", "2026-12-25 08:15:12", title="金十数据整理：每日期货市场要闻速递（2026-12-25）", content="b"))
    )
    client = FlashClient(TZ, session=session)
    items, reached_start = client.fetch_day(
        date(2026, 12, 25),
        upper,
        should_stop=lambda seen: bool(find_digest(seen, MORNING_KEYWORD, date(2026, 12, 25))),
    )
    assert not reached_start
    assert set(items) == {"b"}
    assert len(session.calls) == 1


def test_fetch_newer_only_returns_strictly_newer_items(tz):
    after = datetime(2026, 12, 25, 8, 30, 0, tzinfo=TZ)
    upper = datetime(2026, 12, 25, 9, 0, 0, tzinfo=TZ)
    session = FakeSession(
        lambda params: page(
            raw("x", "2026-12-25 08:55:00", content="new"),
            raw("y", "2026-12-25 08:45:00", content="new"),
            raw("z", "2026-12-25 08:20:00", content="old"),
        )
    )
    client = FlashClient(TZ, session=session)
    assert set(client.fetch_newer(after, upper)) == {"x", "y"}


def test_locked_items_are_flagged(tz):
    session = FakeSession(
        lambda params: page(
            raw("lock", "2026-12-25 10:00:00", content="", lock=True),
            raw("plus", "2026-12-25 10:01:00", content="", exclusive=["plus"]),
            raw("vip", "2026-12-25 10:02:00", content="", exclusive=["vip"]),
            raw("open", "2026-12-25 10:03:00", content="公开"),
        )
    )
    client = FlashClient(TZ, session=session)
    items = {item.id: item for item in client.fetch_page(datetime(2026, 12, 25, 11, 0, tzinfo=TZ))}
    assert items["lock"].locked and items["plus"].locked and items["vip"].locked
    assert not items["open"].locked


def test_retries_server_error_then_succeeds(tz, monkeypatch):
    sleeps = []
    monkeypatch.setattr("brief.api.time_module.sleep", lambda seconds: sleeps.append(seconds))
    responses = [
        FakeResponse(status_code=502),
        FakeResponse(status_code=500),
        page(raw("1", "2026-12-25 10:00:00", content="ok")),
    ]
    session = FakeSession(lambda params: responses.pop(0))
    client = FlashClient(TZ, session=session)
    items = client.fetch_page(datetime(2026, 12, 25, 11, 0, tzinfo=TZ))
    assert [item.id for item in items] == ["1"]
    assert len(session.calls) == 3
    assert sleeps == [1.0, 2.0]


def test_retries_network_error_then_succeeds(tz, monkeypatch):
    monkeypatch.setattr("brief.api.time_module.sleep", lambda seconds: None)
    calls = {"count": 0}

    def handler(params):
        calls["count"] += 1
        if calls["count"] == 1:
            return requests.ConnectionError("boom")
        return page(raw("1", "2026-12-25 10:00:00", content="ok"))

    client = FlashClient(TZ, session=FakeSession(handler))
    assert len(client.fetch_page(datetime(2026, 12, 25, 11, 0, tzinfo=TZ))) == 1
    assert calls["count"] == 2


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(status_code=400),
        FakeResponse(payload={"status": 500, "message": "bad", "data": []}),
        FakeResponse(payload={"status": 200, "data": "not-list"}),
        FakeResponse(payload={"status": 200, "data": [{"id": "1"}]}),
        FakeResponse(payload={"status": 200, "data": [{"id": "1", "time": "2026-12-25 10:00:00", "data": "bad"}]}),
        FakeResponse(json_error=True),
    ],
)
def test_bad_responses_raise_flash_api_error(tz, response):
    client = FlashClient(TZ, session=FakeSession(lambda params: response))
    with pytest.raises(FlashAPIError):
        client.fetch_page(datetime(2026, 12, 25, 11, 0, tzinfo=TZ))


def test_http_error_exhausts_retries(tz, monkeypatch):
    monkeypatch.setattr("brief.api.time_module.sleep", lambda seconds: None)
    session = FakeSession(lambda params: FakeResponse(status_code=503))
    client = FlashClient(TZ, session=session)
    with pytest.raises(FlashAPIError, match="HTTP 503"):
        client.fetch_page(datetime(2026, 12, 25, 11, 0, tzinfo=TZ))
    assert len(session.calls) == 3


def test_selectors_use_recorded_fixture(fixture_items):
    day = date(2026, 12, 25)
    morning = find_digest(fixture_items, MORNING_KEYWORD, day)
    assert morning and "每日期货市场要闻速递" in morning.title
    assert all(find_digest(fixture_items, keyword, day) for keyword in EVENING_KEYWORDS)
    assert find_focus(fixture_items, day) is not None
    assert missing_keywords(SLOTS["morning"], fixture_items, day) == []
    assert missing_keywords(SLOTS["evening"], fixture_items, day) == []
    assert missing_keywords(SLOTS["morning"], fixture_items, date(2026, 12, 24)) == [MORNING_KEYWORD]


def test_selectors_ignore_locked_and_pick_latest(tz):
    day = date(2026, 12, 25)
    locked = _make_item("1", "2026-12-25 08:15:00", "每日期货市场要闻速递（2026-12-25）", "locked", locked=True)
    assert find_digest({"1": locked}, MORNING_KEYWORD, day) is None
    older = _make_item("2", "2026-12-25 08:00:00", "每日期货市场要闻速递（2026-12-25）", "old")
    newer = _make_item("3", "2026-12-25 09:00:00", "每日期货市场要闻速递（2026-12-25）", "new")
    assert find_digest({"2": older, "3": newer}, MORNING_KEYWORD, day).id == "3"
    wrong_day = _make_item("4", "2026-12-24 08:00:00", "每日期货市场要闻速递（2026-12-24）", "x")
    assert find_digest({"4": wrong_day}, MORNING_KEYWORD, day) is None


def _make_item(item_id, time_text, title, content, locked=False):
    from brief.api import FlashItem

    return FlashItem(
        id=item_id,
        time=datetime.strptime(time_text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ),
        title=title,
        content=content,
        locked=locked,
    )
