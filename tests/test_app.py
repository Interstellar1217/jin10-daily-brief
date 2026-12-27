from __future__ import annotations

from datetime import date, datetime

import pytest

from brief.api import SLOTS, FlashAPIError, FlashItem
from brief.app import _next_slot, run_slot
from brief.config import ConfigError
from brief.render import StateStore
from brief.wecom import WecomError
from tests.conftest import TZ


class FakeClient:
    def __init__(self, day_items=None, reached_start=True, fresh_pages=None):
        self.day_items = day_items or {}
        self.reached_start = reached_start
        self.fresh_pages = list(fresh_pages or [])
        self.day_calls = 0
        self.newer_calls = 0

    def fetch_day(self, day, upper, should_stop=None):
        self.day_calls += 1
        if self.day_calls > 1 and self.fresh_pages:
            return self.fresh_pages.pop(0), False
        return dict(self.day_items), self.reached_start

    def fetch_newer(self, after, upper):
        self.newer_calls += 1
        return self.fresh_pages.pop(0) if self.fresh_pages else {}


class Sender:
    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on or set()

    def __call__(self, url, content, timeout=None):
        index = len(self.calls)
        self.calls.append({"url": url, "content": content, "timeout": timeout})
        if index in self.fail_on:
            raise WecomError("模拟发送失败")


def test_non_trading_day_skips_everything(settings):
    client = FakeClient()
    sender = Sender()
    code = run_slot("morning", settings, day=date(2026, 10, 1), client=client, sender=sender)
    assert code == 0
    assert client.day_calls == 0
    assert sender.calls == []


def test_missing_webhook_fails_before_fetch(make_settings):
    cfg = make_settings(wecom_webhook="")
    client = FakeClient()
    sender = Sender()
    now = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)
    with pytest.raises(ConfigError, match="WECOM_WEBHOOK_URL"):
        run_slot("morning", cfg, day=date(2026, 12, 25), client=client, sender=sender, now=now)
    assert client.day_calls == 0
    assert sender.calls == []


def test_send_is_idempotent_and_force_resends(settings, fixture_items, make_settings):
    sender = Sender()
    client = FakeClient(fixture_items)
    now = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)
    cfg = make_settings(wait_seconds=0)
    assert run_slot("morning", cfg, day=date(2026, 12, 25), client=client, sender=sender, now=now) == 1
    assert len(sender.calls) == 1
    assert "金十数据整理：每日期货市场要闻速递（2026-12-25）" in sender.calls[0]["content"]
    assert run_slot("morning", cfg, day=date(2026, 12, 25), client=client, sender=sender, now=now) == 0
    assert len(sender.calls) == 1
    assert run_slot("morning", cfg, day=date(2026, 12, 25), force=True, client=client, sender=sender, now=now) == 1
    assert len(sender.calls) == 2
    state = StateStore(cfg.state_file)
    assert state.seen("2026-12-25:morning", sender.calls[0]["content"])


def test_missing_digest_sends_notice(settings, make_settings):
    sender = Sender()
    client = FakeClient({}, reached_start=True)
    now = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)
    cfg = make_settings(wait_seconds=0)
    assert run_slot("morning", cfg, day=date(2026, 12, 25), client=client, sender=sender, now=now) == 1
    assert "今日暂未发布" in sender.calls[0]["content"]


def test_incomplete_scan_raises_without_sending(settings, make_settings):
    sender = Sender()
    client = FakeClient({}, reached_start=False)
    now = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)
    cfg = make_settings(wait_seconds=0)
    with pytest.raises(FlashAPIError, match="数据可能不完整"):
        run_slot("morning", cfg, day=date(2026, 12, 25), client=client, sender=sender, now=now)
    assert sender.calls == []


def test_wait_polls_and_then_sends(make_settings, monkeypatch):
    day = date(2026, 12, 28)
    now = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)
    fresh_item = FlashItem(
        id="fresh",
        time=datetime(2026, 12, 28, 8, 40, tzinfo=TZ),
        title="金十数据整理：每日期货市场要闻速递（2026-12-28）",
        content="1. 盘前要闻",
        locked=False,
    )
    sleeps = []
    monkeypatch.setattr("brief.app.time_module.sleep", lambda seconds: sleeps.append(seconds))
    client = FakeClient({}, reached_start=True, fresh_pages=[{"fresh": fresh_item}])
    sender = Sender()
    cfg = make_settings(wait_seconds=5, poll_interval=1)
    assert run_slot("morning", cfg, day=day, client=client, sender=sender, now=now) == 1
    assert sleeps == [1]
    assert client.day_calls == 2
    assert "盘前要闻" in sender.calls[0]["content"]
    assert "今日暂未发布" not in sender.calls[0]["content"]


def test_partial_failure_only_resends_unsent_segments(make_settings):
    from brief.render import build_messages

    slot = SLOTS["morning"]
    day = date(2026, 12, 25)
    lines = "<br/>".join(f"{i}. 第{i}条" + "测试内容" * 40 for i in range(1, 40))
    digest = FlashItem(
        id="long",
        time=datetime(2026, 12, 25, 8, 15, tzinfo=TZ),
        title=f"金十数据整理：{slot.keywords[0]}（2026-12-25）",
        content=lines,
        locked=False,
    )
    expected = build_messages(slot, day, {"long": digest}, None, [])
    assert len(expected) >= 3
    client = FakeClient({"long": digest})
    now = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)
    cfg = make_settings(wait_seconds=0)
    first = Sender(fail_on={1})
    with pytest.raises(WecomError):
        run_slot("morning", cfg, day=day, client=client, sender=first, now=now)
    assert len(first.calls) == 2  # 第一条成功，第二条失败，后续未执行
    assert first.calls[1]["content"] == expected[1]
    second = Sender()
    sent = run_slot("morning", cfg, day=day, client=client, sender=second, now=now)
    assert sent == len(expected) - 1
    assert [call["content"] for call in second.calls] == expected[1:]


def test_dry_run_prints_without_sending(settings, fixture_items, make_settings, capsys):
    sender = Sender()
    client = FakeClient(fixture_items)
    cfg = make_settings()
    now = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)
    assert run_slot("evening", cfg, day=date(2026, 12, 25), dry_run=True, client=client, sender=sender, now=now) == 0
    output = capsys.readouterr().out
    assert "大宗商品与外汇要闻" in output
    assert sender.calls == []
    assert not cfg.state_file.exists()


def test_next_slot_ordering(make_settings):
    cfg = make_settings()
    assert _next_slot(cfg, datetime(2026, 12, 28, 8, 0, tzinfo=TZ)) == (
        date(2026, 12, 28),
        "morning",
        datetime(2026, 12, 28, 9, 0, tzinfo=TZ),
    )
    assert _next_slot(cfg, datetime(2026, 12, 28, 9, 0, tzinfo=TZ))[1] == "evening"
    assert _next_slot(cfg, datetime(2026, 12, 28, 20, 0, tzinfo=TZ)) == (
        date(2026, 12, 29),
        "morning",
        datetime(2026, 12, 29, 9, 0, tzinfo=TZ),
    )
