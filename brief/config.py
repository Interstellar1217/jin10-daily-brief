from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ConfigError(ValueError):
    """配置缺失或不合法。"""


def _parse_hhmm(raw: str, name: str) -> time:
    try:
        hour, minute = raw.strip().split(":")
        return time(int(hour), int(minute))
    except (ValueError, AttributeError) as exc:
        raise ConfigError(f"{name} 需要 HH:MM 格式，当前为 {raw!r}") from exc


def _parse_int(raw: str | None, default: int, name: str, minimum: int = 0) -> int:
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 需要整数，当前为 {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{name} 不能小于 {minimum}，当前为 {value}")
    return value


@dataclass(frozen=True)
class Settings:
    wecom_webhook: str
    timezone: ZoneInfo
    morning_time: time
    evening_time: time
    wait_seconds: int
    poll_interval: int
    state_file: Path
    http_timeout: float
    api_base: str

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        tz_name = env.get("BRIEF_TIMEZONE", "Asia/Shanghai")
        try:
            tz = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError as exc:
            raise ConfigError(f"未知时区：{tz_name}") from exc
        timeout_raw = env.get("BRIEF_HTTP_TIMEOUT", "20")
        try:
            timeout = float(timeout_raw)
        except ValueError as exc:
            raise ConfigError(f"BRIEF_HTTP_TIMEOUT 需要数字，当前为 {timeout_raw!r}") from exc
        if timeout <= 0:
            raise ConfigError("BRIEF_HTTP_TIMEOUT 必须大于 0")
        return cls(
            wecom_webhook=env.get("WECOM_WEBHOOK_URL", "").strip(),
            timezone=tz,
            morning_time=_parse_hhmm(env.get("BRIEF_MORNING_TIME", "09:00"), "BRIEF_MORNING_TIME"),
            evening_time=_parse_hhmm(env.get("BRIEF_EVENING_TIME", "20:00"), "BRIEF_EVENING_TIME"),
            wait_seconds=_parse_int(env.get("BRIEF_WAIT_SECONDS"), 300, "BRIEF_WAIT_SECONDS"),
            poll_interval=_parse_int(env.get("BRIEF_POLL_INTERVAL"), 20, "BRIEF_POLL_INTERVAL", minimum=1),
            state_file=Path(env.get("BRIEF_STATE_FILE", "state/sent.json")),
            http_timeout=timeout,
            api_base=env.get("BRIEF_FLASH_API_BASE", "https://flash-api.jin10.com").rstrip("/"),
        )

    def require_webhook(self) -> str:
        if not self.wecom_webhook:
            raise ConfigError("未配置 WECOM_WEBHOOK_URL，无法发送；预览请加 --dry-run")
        return self.wecom_webhook
