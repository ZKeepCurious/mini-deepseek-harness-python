"""从回答文本中抽出 `action-card` 围栏块（对齐 action-cards/src/fence.ts）。"""
from __future__ import annotations

import re

__all__ = [
    "ACTION_CARD_FENCE",
    "action_card_fences",
]

ACTION_CARD_FENCE = "action-card"

_OPENING = re.compile(
    r"^( {0,3})((?:[-+*]|\d{1,9}[.)]) {1,4})?(`{3,}|~{3,})(.*)$")


def _language_of(info: str) -> str:
    trimmed = info.strip()
    cut = re.split(r"[^\w-]", trimmed, maxsplit=1)[0]
    return cut.lower()


def _opened(line: str) -> dict | None:
    opening = _OPENING.match(line)
    if opening is None:
        return None
    indent, item, marker, info = opening.group(1, 2, 3, 4)
    if marker.startswith("`") and "`" in info:
        return None
    width = len(indent) + (len(item) if item else 0)
    closing_indent = (0 if item is None else width) + 3
    closing = re.compile(
        rf"^ {{0,{closing_indent}}}{re.escape(marker[0])}{{{len(marker)},}}[ \t]*$")
    outdent = re.compile(rf"^ {{0,{width}}}")
    return {
        "closing": closing,
        "outdent": outdent,
        "content": [] if _language_of(info) == ACTION_CARD_FENCE else None,
    }


def action_card_fences(text: str) -> list[str]:
    """按文本顺序返回 language 为 action-card 的围栏内容。未闭合围栏读到文末。"""
    found: list[str] = []
    fence: dict | None = None
    for line in re.split(r"\r?\n", text):
        if fence is None:
            fence = _opened(line)
            continue
        if fence["closing"].match(line):
            if fence["content"] is not None:
                found.append("\n".join(fence["content"]))
            fence = None
            continue
        if fence["content"] is not None:
            fence["content"].append(fence["outdent"].sub("", line, count=1))
    if fence is not None and fence["content"] is not None:
        found.append("\n".join(fence["content"]))
    return found
