from __future__ import annotations

import re
from datetime import date, datetime

from brief.api import MORNING_KEYWORD, SLOTS, FlashItem, find_digest, find_focus, missing_keywords
from brief.render import MAX_WECOM_BYTES, build_messages, html_to_lines, utf8_len
from tests.conftest import TZ

DAY = date(2026, 12, 25)


def test_html_to_lines_converts_breaks_and_sections():
    html = '<b> 能源：</b><br/><span class="section-news">1. 甲 &amp; 乙</span><br/><span>2. 丙</span>'
    lines = html_to_lines(html)
    assert lines == ["能源：", "1. 甲 & 乙", "2. 丙"]


def test_html_to_lines_handles_empty_and_entities():
    assert html_to_lines("") == []
    assert html_to_lines("&lt;标签&gt;&nbsp;&nbsp;正文") == ["<标签> 正文"]


def test_morning_message_from_fixture(fixture_items):
    slot = SLOTS["morning"]
    missing = missing_keywords(slot, fixture_items, DAY)
    messages = build_messages(slot, DAY, fixture_items, find_focus(fixture_items, DAY), missing)
    assert len(messages) == 1
    message = messages[0]
    assert message.startswith("## 12月25日 周五 期货要闻\n\n")
    assert "**金十数据整理：每日期货市场要闻速递（2026-12-25）**" in message
    assert "1. 据SMM" in message and "10. 国际油价" in message
    assert "**今日关注**" in message
    assert message.endswith("> 来源：金十数据｜仅供参考，不构成投资建议")
    assert utf8_len(message) <= MAX_WECOM_BYTES


def test_evening_message_from_fixture(fixture_items):
    slot = SLOTS["evening"]
    missing = missing_keywords(slot, fixture_items, DAY)
    messages = build_messages(slot, DAY, fixture_items, None, missing)
    assert len(messages) == 1
    message = messages[0]
    assert message.startswith("## 12月25日 周五 大宗商品与外汇要闻\n\n")
    assert "**金十数据整理：每日全球大宗商品市场要闻速递（2026-12-25）**" in message
    assert "**能源：**" in message and "**矿业/贵金属：**" in message
    assert "**金十数据整理：每日全球外汇市场要闻速递（2026-12-25）**" in message
    assert "**美元：**" in message
    assert "**今日关注**" not in message
    assert utf8_len(message) <= MAX_WECOM_BYTES


def test_missing_digest_notice_and_focus_still_sent(fixture_items):
    slot = SLOTS["morning"]
    focus = find_focus(fixture_items, DAY)
    messages = build_messages(slot, DAY, {}, focus, [MORNING_KEYWORD])
    assert len(messages) == 1
    message = messages[0]
    assert "**每日期货市场要闻速递：今日暂未发布**" in message
    assert "**今日关注**" in message
    assert "①" in message
    assert message.endswith("> 来源：金十数据｜仅供参考，不构成投资建议")


def test_all_missing_still_produces_message():
    slot = SLOTS["evening"]
    messages = build_messages(slot, DAY, {}, None, list(slot.keywords))
    assert len(messages) == 1
    for keyword in slot.keywords:
        assert f"{keyword}：今日暂未发布" in messages[0]


def _long_digest(line_count=60, repeat=30):
    content = "<br/>".join(f"<span>{i}. 第{i}条" + "测试内容" * repeat + "</span>" for i in range(1, line_count + 1))
    return FlashItem(
        id="long",
        time=datetime(2026, 12, 25, 8, 15, tzinfo=TZ),
        title="金十数据整理：每日期货市场要闻速递（2026-12-25）",
        content=content,
        locked=False,
    )


def test_long_content_is_split_without_losing_items():
    item = _long_digest()
    items = {item.id: item}
    slot = SLOTS["morning"]
    messages = build_messages(slot, DAY, items, None, [])
    assert 1 < len(messages)
    total = len(messages)
    for index, message in enumerate(messages, start=1):
        assert utf8_len(message) <= MAX_WECOM_BYTES
        assert message.startswith(f"## 12月25日 周五 期货要闻（{index}/{total}）\n\n")
        assert message.endswith("> 来源：金十数据｜仅供参考，不构成投资建议")
    numbers = [int(match) for message in messages for match in re.findall(r"(?m)^(\d+)\. 第\d+条", message)]
    assert numbers == list(range(1, 61))
    assert messages[0].count("**金十数据整理：每日期货市场要闻速递（2026-12-25）**") == 1
    assert sum(message.count("**金十数据整理：每日期货市场要闻速递（2026-12-25）**") for message in messages) == 1


def test_single_huge_line_is_split_by_bytes():
    huge = FlashItem(
        id="huge",
        time=datetime(2026, 12, 25, 8, 15, tzinfo=TZ),
        title="金十数据整理：每日期货市场要闻速递（2026-12-25）",
        content="1. " + "超" * 3000,
        locked=False,
    )
    slot = SLOTS["morning"]
    messages = build_messages(slot, DAY, {"huge": huge}, None, [])
    assert len(messages) > 1
    assert all(utf8_len(message) <= MAX_WECOM_BYTES for message in messages)
    joined = "".join(messages)
    assert joined.count("超") == 3000
    assert "1. " in messages[0]


def test_title_only_considers_items_of_the_day(fixture_items):
    slot = SLOTS["morning"]
    assert find_digest(fixture_items, slot.keywords[0], DAY) is not None
    assert find_digest(fixture_items, slot.keywords[0], date(2026, 12, 24)) is None
