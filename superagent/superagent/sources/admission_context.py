from __future__ import annotations

from typing import Any

from superagent.infra.commands import GhCommands


def thread_window(messages: list[dict[str, Any]], source_id: str) -> dict[str, Any]:
    trigger_idx = next((i for i, m in enumerate(messages) if m.get("id") == source_id), -1)
    selected = [
        {"message": message, "index": index}
        for index, message in enumerate(messages)
        if index < 5 or (trigger_idx >= 0 and abs(index - trigger_idx) <= 5)
    ]
    previous = -1
    entries: list[dict[str, Any]] = []
    for item in selected:
        index = item["index"]
        omitted_before = index - previous - 1
        previous = index
        entries.append(
            {
                "message": item["message"],
                "position": index + 1,
                "omitted_before": omitted_before,
            }
        )
    return {
        "entries": entries,
        "source_found": trigger_idx >= 0,
        "loaded_messages": len(messages),
        "omitted_after": len(messages) - previous - 1,
    }


async def admission_context(
    context: dict[str, Any],
    commands: GhCommands,
    max_pages: int,
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    seen: set[str] = set()
    cursors: set[str] = set()
    next_cursor: str | None = None
    status: str | None = None
    more = True
    for page in range(max_pages):
        if not more:
            break
        result = await context["read"](commands, "thread", next_cursor)
        for message in result.get("messages", []):
            mid = message.get("id")
            if mid and mid not in seen:
                seen.add(mid)
                messages.append(message)
        if status is None and result.get("status"):
            status = result["status"]
        next_cursor = result.get("next")
        more = next_cursor is not None
        if next_cursor is not None:
            if next_cursor in cursors:
                raise RuntimeError("Thread pagination repeated a cursor; context is incomplete")
            cursors.add(next_cursor)
    window = thread_window(messages, context["messageId"])
    out: dict[str, Any] = {
        "messages": messages,
        "window": window,
        "complete": not more,
        "next": next_cursor if more else None,
    }
    if status:
        out["status"] = status
    return out