from __future__ import annotations

import pytest
import requests

from brief.wecom import WecomError, send_markdown

URL = "https://wecom.test/hook"


class FakeResponse:
    def __init__(self, status_code=200, payload=None, json_error=False):
        self.status_code = status_code
        self.payload = payload
        self.json_error = json_error

    def json(self):
        if self.json_error:
            raise ValueError("bad json")
        return self.payload


class FakeSession:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def test_send_success_and_payload():
    session = FakeSession([FakeResponse(200, {"errcode": 0, "errmsg": "ok"})])
    send_markdown(URL, "## 测试\n内容", timeout=9, session=session)
    assert len(session.calls) == 1
    call = session.calls[0]
    assert call["url"] == URL
    assert call["timeout"] == 9
    assert call["json"] == {"msgtype": "markdown", "markdown": {"content": "## 测试\n内容"}}


def test_errcode_is_not_retried():
    session = FakeSession([FakeResponse(200, {"errcode": 93000, "errmsg": "invalid webhook url"})])
    with pytest.raises(WecomError, match="errcode=93000"):
        send_markdown(URL, "内容", session=session)
    assert len(session.calls) == 1


def test_http_500_is_retried_then_succeeds(monkeypatch):
    sleeps = []
    monkeypatch.setattr("brief.wecom.time_module.sleep", lambda seconds: sleeps.append(seconds))
    session = FakeSession(
        [
            FakeResponse(502),
            FakeResponse(500),
            FakeResponse(200, {"errcode": 0, "errmsg": "ok"}),
        ]
    )
    send_markdown(URL, "内容", session=session)
    assert len(session.calls) == 3
    assert sleeps == [1.0, 2.0]


def test_http_4xx_is_not_retried():
    session = FakeSession([FakeResponse(400, {})])
    with pytest.raises(WecomError, match="HTTP 400"):
        send_markdown(URL, "内容", session=session)
    assert len(session.calls) == 1


def test_network_error_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setattr("brief.wecom.time_module.sleep", lambda seconds: None)
    session = FakeSession(
        [
            requests.ConnectionError("boom"),
            FakeResponse(200, {"errcode": 0, "errmsg": "ok"}),
        ]
    )
    send_markdown(URL, "内容", session=session)
    assert len(session.calls) == 2


def test_network_error_exhausts_retries(monkeypatch):
    monkeypatch.setattr("brief.wecom.time_module.sleep", lambda seconds: None)
    session = FakeSession([requests.Timeout("t1"), requests.Timeout("t2"), requests.Timeout("t3")])
    with pytest.raises(WecomError, match="Timeout"):
        send_markdown(URL, "内容", session=session)
    assert len(session.calls) == 3


def test_non_json_response_raises():
    session = FakeSession([FakeResponse(200, json_error=True)])
    with pytest.raises(WecomError, match="非 JSON"):
        send_markdown(URL, "内容", session=session)


def test_oversized_message_rejected_before_request():
    session = FakeSession([])
    with pytest.raises(WecomError, match="4096"):
        send_markdown(URL, "汉" * 1400, session=session)
    assert session.calls == []
