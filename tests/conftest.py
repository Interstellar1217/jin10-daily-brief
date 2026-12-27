from __future__ import annotations

import json
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from brief.api import FlashItem
from brief.config import Settings

TZ = ZoneInfo("Asia/Shanghai")
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "flash_items_2026-12-25.json"


@pytest.fixture
def tz():
    return TZ


@pytest.fixture
def fixture_items():
    payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    items = {}
    for raw in payload["items"]:
        item = FlashItem.from_raw(raw, TZ)
        items[item.id] = item
    return items


@pytest.fixture
def make_settings(tmp_path):
    def factory(**overrides):
        values = {
            "wecom_webhook": "https://wecom.test/hook",
            "timezone": TZ,
            "morning_time": time(9, 0),
            "evening_time": time(20, 0),
            "wait_seconds": 0,
            "poll_interval": 1,
            "state_file": tmp_path / "state" / "sent.json",
            "http_timeout": 5.0,
            "api_base": "https://flash-api.test",
        }
        values.update(overrides)
        return Settings(**values)

    return factory


@pytest.fixture
def settings(make_settings):
    return make_settings()
