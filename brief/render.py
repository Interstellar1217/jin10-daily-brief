from __future__ import annotations

import hashlib
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path

from .api import FOCUS_KEYWORD, FlashItem, find_digest

MAX_WECOM_BYTES = 4096
MESSAGE_LIMIT_BYTES = 4000
FOOTER = "> 来源：金十数据｜仅供参考，不构成投资建议"


class StateError(RuntimeError):
    """发送状态文件损坏或无法写入。"""


class _LineExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"br", "p", "div", "li", "tr"}:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "div", "li", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def html_to_lines(html: str) -> list[str]:
    parser = _LineExtractor()
    parser.feed(html or "")
    parser.close()
    lines: list[str] = []
    for raw in "".join(parser.parts).replace("\r", "\n").split("\n"):
        line = re.sub(r"[ \t\u3000\xa0]+", " ", raw).strip()
        if line:
            lines.append(line)
    return lines


def _style_line(line: str) -> str:
    if re.match(r"^\d+\.\s", line) or re.match(r"^[①-⑳]", line):
        return line
    if len(line) <= 30 and line.endswith(("：", ":")):
        return f"**{line}**"
    if line.startswith("【") and line.endswith("】"):
        return f"**{line[1:-1]}**"
    return line


def _split_long_block(block: str, first_limit: int, budget: int) -> list[str]:
    parts: list[str] = []
    current = ""
    limit = first_limit
    for char in block:
        if current and utf8_len(current + char) > limit:
            parts.append(current)
            current = ""
            limit = budget
        current += char
    if current:
        parts.append(current)
    return parts


def _is_heading(block: str) -> bool:
    return block.startswith("**") and block.endswith("**")


def _pack_blocks(header: str, blocks: list[str], footer: str, max_bytes: int) -> list[str]:
    reserve = utf8_len(header) + utf8_len(footer) + 64
    budget = max_bytes - reserve
    chunks: list[list[str]] = []
    current: list[str] = []
    used = 0

    def flush() -> None:
        nonlocal current, used
        while current and current[-1] == "":
            current.pop()
        if current:
            chunks.append(current)
        current, used = [], 0

    for index, block in enumerate(blocks):
        if block == "":
            if current and current[-1] != "":
                current.append("")
                used += 1
            continue
        block_len = utf8_len(block) + 1
        next_block = blocks[index + 1] if index + 1 < len(blocks) else None
        if _is_heading(block) and next_block and current and used + block_len + utf8_len(next_block) + 2 > budget:
            flush()
        if block_len > budget:
            if current:
                first_limit = max(200, budget - used - 1)
                parts = _split_long_block(block, first_limit, budget)
                current.append(parts[0])
                flush()
                chunks.extend([part] for part in parts[1:])
            else:
                chunks.extend([part] for part in _split_long_block(block, budget, budget))
            continue
        if current and used + block_len > budget:
            flush()
        current.append(block)
        used += block_len
    flush()

    total = len(chunks)
    messages = []
    for index, chunk in enumerate(chunks, start=1):
        title = header if total == 1 else f"{header}（{index}/{total}）"
        messages.append(f"{title}\n\n" + "\n".join(chunk) + f"\n\n{footer}")
    return messages


def build_messages(
    slot,
    day,
    items: dict[str, FlashItem],
    focus: FlashItem | None,
    missing: list[str],
    max_bytes: int = MESSAGE_LIMIT_BYTES,
) -> list[str]:
    weekday = "一二三四五六日"[day.weekday()]
    header = f"## {day.month}月{day.day}日 周{weekday} {slot.header}"
    blocks: list[str] = []

    def add_heading(text: str) -> None:
        if blocks and blocks[-1] != "":
            blocks.append("")
        blocks.append(text)

    for keyword in slot.keywords:
        digest = find_digest(items, keyword, day)
        if digest:
            add_heading(f"**{digest.title}**")
            blocks.extend(_style_line(line) for line in html_to_lines(digest.content))
        elif keyword in missing:
            add_heading(f"**{keyword}：今日暂未发布**")

    if slot.include_focus and focus:
        lines = html_to_lines(focus.content)
        if lines and FOCUS_KEYWORD in lines[0]:
            lines = lines[1:]
        if lines:
            add_heading("**今日关注**")
            blocks.extend(_style_line(line) for line in lines)

    if not blocks:
        blocks = ["（今日暂无更新）"]

    messages = _pack_blocks(header, blocks, FOOTER, max_bytes)
    for message in messages:
        if utf8_len(message) > MAX_WECOM_BYTES:
            raise ValueError("消息超过企业微信 4096 字节限制")
    return messages


class StateStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _load(self) -> dict:
        if not self.path.exists():
            return {"version": 1, "sent": {}}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StateError(f"发送状态文件无法解析：{self.path}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("sent"), dict):
            raise StateError(f"发送状态文件格式异常：{self.path}")
        return payload

    def _save(self, payload: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            raise StateError(f"发送状态写入失败：{self.path}") from exc

    @staticmethod
    def digest(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]

    def seen(self, key: str, content: str) -> bool:
        payload = self._load()
        return self.digest(content) in payload["sent"].get(key, [])

    def mark(self, key: str, content: str) -> None:
        payload = self._load()
        hashes = payload["sent"].setdefault(key, [])
        digest = self.digest(content)
        if digest not in hashes:
            hashes.append(digest)
            self._save(payload)
