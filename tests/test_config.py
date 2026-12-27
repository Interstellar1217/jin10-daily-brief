from __future__ import annotations

from datetime import time
from pathlib import Path

import pytest

from brief.config import ConfigError, Settings


def test_defaults_without_env():
    settings = Settings.from_env({})
    assert settings.wecom_webhook == ""
    assert settings.timezone.key == "Asia/Shanghai"
    assert settings.morning_time == time(9, 0)
    assert settings.evening_time == time(20, 0)
    assert settings.wait_seconds == 300
    assert settings.poll_interval == 20
    assert settings.state_file == Path("state/sent.json")
    assert settings.http_timeout == 20.0
    assert settings.api_base == "https://flash-api.jin10.com"


def test_env_overrides():
    settings = Settings.from_env(
        {
            "WECOM_WEBHOOK_URL": " https://wecom.test/hook ",
            "BRIEF_TIMEZONE": "Asia/Shanghai",
            "BRIEF_MORNING_TIME": "08:45",
            "BRIEF_EVENING_TIME": "20:30",
            "BRIEF_WAIT_SECONDS": "0",
            "BRIEF_POLL_INTERVAL": "5",
            "BRIEF_STATE_FILE": "/tmp/sent.json",
            "BRIEF_HTTP_TIMEOUT": "12.5",
            "BRIEF_FLASH_API_BASE": "https://flash.test/",
        }
    )
    assert settings.wecom_webhook == "https://wecom.test/hook"
    assert settings.morning_time == time(8, 45)
    assert settings.evening_time == time(20, 30)
    assert settings.wait_seconds == 0
    assert settings.poll_interval == 5
    assert str(settings.state_file).replace("\\", "/") == "/tmp/sent.json"
    assert settings.http_timeout == 12.5
    assert settings.api_base == "https://flash.test"


@pytest.mark.parametrize(
    "env",
    [
        {"BRIEF_MORNING_TIME": "9点"},
        {"BRIEF_EVENING_TIME": "25:00"},
        {"BRIEF_WAIT_SECONDS": "-1"},
        {"BRIEF_WAIT_SECONDS": "abc"},
        {"BRIEF_POLL_INTERVAL": "0"},
        {"BRIEF_HTTP_TIMEOUT": "0"},
        {"BRIEF_HTTP_TIMEOUT": "abc"},
        {"BRIEF_TIMEZONE": "Mars/Phobos"},
    ],
)
def test_invalid_env_raises_config_error(env):
    with pytest.raises(ConfigError):
        Settings.from_env(env)


def test_require_webhook():
    with pytest.raises(ConfigError, match="WECOM_WEBHOOK_URL"):
        Settings.from_env({}).require_webhook()
    settings = Settings.from_env({"WECOM_WEBHOOK_URL": "https://wecom.test/hook"})
    assert settings.require_webhook() == "https://wecom.test/hook"
