from __future__ import annotations

from typing import Callable

__all__ = ["DIALOGUE_SOURCE_KINDS", "cut_middle", "recent_messages"]

DIALOGUE_SOURCE_KINDS = frozenset({
    "user",
    "user-question-reply",
    "im",
    "agent-message",
    "team-message",
    "goal",
    "schedule",
    "webhook",
})


def cut_middle(text: str, limits: dict) -> str:
    threshold = limits["thresholdChars"]
    if len(text) <= threshold:
        return text
    points = list(text)
    if len(points) <= threshold:
        return text
    head = "".join(points[:limits["headChars"]])
    tail = "".join(points[len(points) - limits["tailChars"]:])
    omitted = len(points) - limits["headChars"] - limits["tailChars"]
    return f"{head}\n[... {omitted} characters omitted ...]\n{tail}"


def _content_text(content: list, file_text: Callable[[dict], str]) -> str:
    parts: list[str] = []
    for block in content:
        btype = block.get("type")
        if btype == "text":
            parts.append(block.get("text", ""))
        elif btype == "image":
            attachment = block.get("attachment") or {}
            name = attachment.get("name")
            parts.append("[image]" if name is None else f"[image: {name}]")
        elif btype == "file":
            parts.append(file_text(block.get("attachment") or {}))
    return "\n".join(parts).strip()


def _message_entries(
    message: dict,
    file_text: Callable[[dict], str],
    limits: dict,
    results: dict[str, dict],
    failed_tool_calls: bool,
) -> list[str]:
    role = message.get("role")
    if role == "user":
        source = message.get("source") or {}
        if source.get("kind") not in DIALOGUE_SOURCE_KINDS:
            return []
        text = _content_text(message.get("content") or [], file_text)
        return [] if text == "" else [f"[User] {text}"]
    if role != "assistant":
        return []
    entries: list[str] = []
    text = "\n".join(
        block.get("text", "")
        for block in message.get("content") or []
        if block.get("type") == "text"
    ).strip()
    if text:
        entries.append(f"[Assistant] {text}")
    for block in message.get("content") or []:
        if block.get("type") != "tool-call":
            continue
        result = results.get(block.get("id"))
        failed = bool(result and result.get("isError") is True)
        if failed and not failed_tool_calls:
            continue
        entries.append(
            f"[Tool call] {block.get('name')}({cut_middle(block.get('arguments', ''), limits)})"
        )
        if result is not None:
            label = "[Tool error]" if failed else "[Tool result]"
            body = cut_middle(_content_text(result.get("content") or [], file_text), limits)
            entries.append(f"{label} {body}".rstrip())
    return entries


def recent_messages(
    messages: list,
    budget_tokens: int,
    price: Callable[[dict], int],
    file_text: Callable[[dict], str],
    limits: dict,
    failed_tool_calls: bool = False,
) -> str | None:
    kept: list[str] = []
    results: dict[str, dict] = {}
    used_tokens = 0
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if message.get("role") == "tool":
            call_id = message.get("toolCallId")
            if isinstance(call_id, str):
                results[call_id] = message
            continue
        entries = _message_entries(message, file_text, limits, results, failed_tool_calls)
        if message.get("role") == "assistant":
            results.clear()
        if not entries:
            continue
        recorded = "\n".join(entries)
        used_tokens += price({**message, "content": [{"type": "text", "text": recorded}]})
        if used_tokens > budget_tokens:
            break
        kept.append(recorded)
    if not kept:
        return None
    kept.reverse()
    return "\n\n".join(kept)
