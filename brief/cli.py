from __future__ import annotations

import argparse
import logging
import sys
import threading
from datetime import date

from .api import SLOTS
from .app import install_signal_handlers, run_schedule, run_slot
from .calendar import CalendarError
from .config import ConfigError, Settings
from .render import StateError
from .wecom import WecomError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m brief",
        description="金十每日要闻简报：采集公开快讯接口并推送到企业微信。",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="输出调试日志")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name in SLOTS:
        sub = subparsers.add_parser(name, help=f"生成并推送 {name} 时段简报")
        sub.add_argument("--date", help="指定日期 YYYY-MM-DD（默认今天，仅用于预览或补发）")
        sub.add_argument("--dry-run", action="store_true", help="只打印消息，不发送、不写状态")
        sub.add_argument("--force", action="store_true", help="忽略已发送记录，强制重发")
        sub.add_argument("--wait", type=int, default=None, help="等待当日内容发布的最长秒数，0 表示不等待")

    subparsers.add_parser("schedule", help="常驻运行，按 BRIEF_MORNING_TIME / BRIEF_EVENING_TIME 定时推送")
    return parser


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stderr,
    )


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    _configure_logging(args.verbose)
    try:
        settings = Settings.from_env()
        if args.command == "schedule":
            stop_event = threading.Event()
            install_signal_handlers(stop_event)
            run_schedule(settings, stop_event=stop_event)
            return 0
        day = date.fromisoformat(args.date) if args.date else None
        run_slot(
            args.command,
            settings,
            day=day,
            dry_run=args.dry_run,
            force=args.force,
            wait_seconds=args.wait,
        )
        return 0
    except (ConfigError, CalendarError, StateError, WecomError, ValueError) as exc:
        logging.getLogger("brief").error("%s", exc)
        return 2
    except Exception as exc:  # 网络等运行时错误
        logging.getLogger("brief").error("执行失败：%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
