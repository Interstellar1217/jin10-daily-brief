from __future__ import annotations

from datetime import date

from brief.cli import main
from brief.config import ConfigError


def test_dry_run_parses_options(monkeypatch, settings):
    captured = {}
    monkeypatch.setattr("brief.cli.Settings.from_env", lambda: settings)
    monkeypatch.setattr("brief.cli.run_slot", lambda slot, cfg, **kwargs: captured.update({"slot": slot, **kwargs}) or 0)
    code = main(["morning", "--date", "2026-12-25", "--dry-run", "--force", "--wait", "0"])
    assert code == 0
    assert captured == {
        "slot": "morning",
        "day": date(2026, 12, 25),
        "dry_run": True,
        "force": True,
        "wait_seconds": 0,
    }


def test_default_date_is_none(monkeypatch, settings):
    captured = {}
    monkeypatch.setattr("brief.cli.Settings.from_env", lambda: settings)
    monkeypatch.setattr("brief.cli.run_slot", lambda slot, cfg, **kwargs: captured.update({"slot": slot, **kwargs}) or 0)
    assert main(["evening"]) == 0
    assert captured["day"] is None
    assert captured["dry_run"] is False


def test_invalid_date_returns_2(monkeypatch, settings):
    monkeypatch.setattr("brief.cli.Settings.from_env", lambda: settings)
    monkeypatch.setattr("brief.cli.run_slot", lambda *args, **kwargs: 0)
    assert main(["morning", "--date", "2026/12/25"]) == 2


def test_config_error_returns_2(monkeypatch):
    def fail():
        raise ConfigError("未配置 WECOM_WEBHOOK_URL")

    monkeypatch.setattr("brief.cli.Settings.from_env", fail)
    assert main(["morning"]) == 2


def test_runtime_error_returns_1(monkeypatch, settings):
    monkeypatch.setattr("brief.cli.Settings.from_env", lambda: settings)

    def fail(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr("brief.cli.run_slot", fail)
    assert main(["morning"]) == 1


def test_schedule_command(monkeypatch, settings):
    called = {}
    monkeypatch.setattr("brief.cli.Settings.from_env", lambda: settings)
    monkeypatch.setattr("brief.cli.run_schedule", lambda cfg, stop_event: called.update({"ran": True, "event": stop_event}))
    monkeypatch.setattr("brief.cli.install_signal_handlers", lambda event: None)
    assert main(["schedule"]) == 0
    assert called["ran"]
