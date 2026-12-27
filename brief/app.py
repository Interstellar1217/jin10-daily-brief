from __future__ import annotations

import logging
import signal
import time as time_module
from datetime import date, datetime, timedelta
from datetime import time as datetime_time

from .api import SLOTS, FlashAPIError, FlashClient, find_focus, missing_keywords
from .calendar import CalendarError, is_trading_day
from .config import ConfigError, Settings
from .render import StateStore, build_messages
from .wecom import send_markdown

logger = logging.getLogger("brief")

SEGMENT_DELAY_SECONDS = 1.0
SCHEDULE_GRACE_SECONDS = 300


def _targets_found(slot, day):
    def check(items):
        return not missing_keywords(slot, items, day)

    return check


def run_slot(
    slot_name: str,
    settings: Settings,
    *,
    day: date | None = None,
    dry_run: bool = False,
    force: bool = False,
    wait_seconds: int | None = None,
    client: FlashClient | None = None,
    store: StateStore | None = None,
    sender=send_markdown,
    now: datetime | None = None,
) -> int:
    slot = SLOTS[slot_name]
    fixed_now = now

    def current() -> datetime:
        return fixed_now if fixed_now is not None else datetime.now(settings.timezone)

    now = current()
    day = day or now.date()
    if not is_trading_day(day):
        logger.info("%s 非交易日，跳过", day.isoformat())
        return 0
    if not dry_run:
        settings.require_webhook()

    client = client or FlashClient(settings.timezone, base_url=settings.api_base, timeout=settings.http_timeout)
    upper = now if day == now.date() else datetime.combine(day, datetime_time(23, 59, 59), tzinfo=settings.timezone)

    items, reached_start = client.fetch_day(day, upper, should_stop=_targets_found(slot, day))
    missing = missing_keywords(slot, items, day)

    if missing and day == now.date() and not dry_run:
        wait = settings.wait_seconds if wait_seconds is None else wait_seconds
        if wait > 0:
            newest = max((item.time for item in items.values()), default=None)
            deadline = time_module.monotonic() + wait
            while missing:
                remaining = deadline - time_module.monotonic()
                if remaining <= 0:
                    break
                time_module.sleep(min(settings.poll_interval, remaining))
                upper = current()
                fresh = client.fetch_newer(newest, upper) if newest else client.fetch_day(day, upper)[0]
                if fresh:
                    items.update(fresh)
                    fresh_newest = max(item.time for item in fresh.values())
                    newest = fresh_newest if newest is None else max(newest, fresh_newest)
                missing = missing_keywords(slot, items, day)

    if missing and not reached_start:
        raise FlashAPIError(f"未扫描到 {day.isoformat()} 00:00，数据可能不完整，本次不推送")
    if missing:
        logger.warning("%s %s 未发布：%s", day.isoformat(), slot_name, "、".join(missing))

    focus = find_focus(items, day) if slot.include_focus else None
    messages = build_messages(slot, day, items, focus, missing)
    key = f"{day.isoformat()}:{slot_name}"

    if dry_run:
        for index, message in enumerate(messages, start=1):
            if index > 1:
                print("\n" + "=" * 40 + "\n")
            print(message)
        logger.info("预览完成：%s %s 共 %d 条消息，未发送", day.isoformat(), slot_name, len(messages))
        return 0

    store = store or StateStore(settings.state_file)
    sent_count = 0
    for message in messages:
        if not force and store.seen(key, message):
            logger.info("已发送过，跳过：%s 分段 %s", key, StateStore.digest(message))
            continue
        sender(settings.wecom_webhook, message, timeout=settings.http_timeout)
        store.mark(key, message)
        sent_count += 1
        logger.info("已发送：%s 分段 %s（%d 字节）", key, StateStore.digest(message), len(message.encode("utf-8")))
        if sent_count < len(messages):
            time_module.sleep(SEGMENT_DELAY_SECONDS)
    if sent_count == 0:
        logger.info("%s 全部已发送过，未重复推送", key)
    return sent_count


def _next_slot(settings: Settings, now: datetime) -> tuple[date, str, datetime]:
    candidates = []
    for offset in (0, 1):
        day = now.date() + timedelta(days=offset)
        for slot_name, slot_time in (("morning", settings.morning_time), ("evening", settings.evening_time)):
            trigger = datetime.combine(day, slot_time, tzinfo=settings.timezone)
            candidates.append((trigger, day, slot_name))
    candidates.sort(key=lambda item: item[0])
    for trigger, day, slot_name in candidates:
        if trigger > now:
            return day, slot_name, trigger
    raise AssertionError("unreachable")


def run_schedule(settings: Settings, *, stop_event=None, sleep=time_module.sleep) -> None:
    fired: set[tuple[date, str]] = set()
    logger.info(
        "调度已启动：morning=%s evening=%s（%s）",
        settings.morning_time.strftime("%H:%M"),
        settings.evening_time.strftime("%H:%M"),
        settings.timezone,
    )
    while stop_event is None or not stop_event.is_set():
        now = datetime.now(settings.timezone)
        today = now.date()
        fired = {key for key in fired if key[0] >= today}
        for slot_name, slot_time in (("morning", settings.morning_time), ("evening", settings.evening_time)):
            key = (today, slot_name)
            if key in fired:
                continue
            trigger = datetime.combine(today, slot_time, tzinfo=settings.timezone)
            if trigger <= now < trigger + timedelta(seconds=SCHEDULE_GRACE_SECONDS):
                fired.add(key)
                try:
                    run_slot(slot_name, settings)
                except (FlashAPIError, ConfigError, CalendarError, ValueError, OSError) as exc:
                    logger.error("%s %s 推送失败：%s", today.isoformat(), slot_name, exc)
                except Exception:
                    logger.exception("%s %s 推送异常", today.isoformat(), slot_name)
        _, _, next_trigger = _next_slot(settings, datetime.now(settings.timezone))
        wait = max(1.0, min(30.0, (next_trigger - datetime.now(settings.timezone)).total_seconds()))
        stop_event.wait(wait) if stop_event is not None else sleep(wait)


def install_signal_handlers(stop_event) -> None:
    def handler(signum, frame):
        logger.info("收到退出信号 %s，正在停止", signum)
        stop_event.set()

    try:
        signal.signal(signal.SIGINT, handler)
        signal.signal(signal.SIGTERM, handler)
    except (ValueError, OSError):
        pass
