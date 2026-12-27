from __future__ import annotations

import time as time_module

import requests

from .render import MAX_WECOM_BYTES, utf8_len


class WecomError(RuntimeError):
    """企业微信机器人返回错误。"""


def send_markdown(
    webhook_url: str,
    content: str,
    *,
    timeout: float = 20.0,
    retries: int = 2,
    retry_delay: float = 1.0,
    session=None,
) -> None:
    if utf8_len(content) > MAX_WECOM_BYTES:
        raise WecomError(f"消息长度 {utf8_len(content)} 字节，超过企业微信 {MAX_WECOM_BYTES} 字节限制")
    session = session or requests.Session()
    payload = {"msgtype": "markdown", "markdown": {"content": content}}
    for attempt in range(retries + 1):
        try:
            response = session.post(webhook_url, json=payload, timeout=timeout)
        except requests.RequestException as exc:
            if attempt < retries:
                time_module.sleep(retry_delay * (attempt + 1))
                continue
            raise WecomError(f"企业微信请求失败：{type(exc).__name__}") from exc
        if response.status_code >= 500 and attempt < retries:
            time_module.sleep(retry_delay * (attempt + 1))
            continue
        if response.status_code != 200:
            raise WecomError(f"企业微信返回 HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:
            raise WecomError("企业微信返回非 JSON") from exc
        errcode = body.get("errcode") if isinstance(body, dict) else None
        if errcode != 0:
            errmsg = body.get("errmsg") if isinstance(body, dict) else None
            raise WecomError(f"企业微信返回 errcode={errcode} errmsg={errmsg}")
        return
    raise WecomError("企业微信重试耗尽")
