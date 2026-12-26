from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from superagent.core.model import live_ticket

POLL_HORIZON_MS = 14 * 24 * 3600_000


def polled(ctx: dict[str, Any], thread: dict[str, Any], now: int | None = None) -> bool:
    if now is None:
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
    tickets = [ctx["tickets"].get(sub_id) for sub_id in thread.get("subscriptions", [])]
    if any(ticket and live_ticket(ticket) for ticket in tickets):
        return True
    times: list[int] = []
    for raw in [thread.get("lastAt") or thread.get("createdAt"), *[
        (ticket or {}).get("ended", {}).get("at", "") for ticket in tickets
    ]]:
        if not raw:
            continue
        try:
            if raw.endswith("Z"):
                ms = int(datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp() * 1000)
            else:
                ms = int(datetime.fromisoformat(raw).timestamp() * 1000)
        except ValueError:
            continue
        times.append(ms)
    if not times:
        return False
    return now - max(times) < POLL_HORIZON_MS


def cursor_at(started: str) -> str:
    ms = int(datetime.fromisoformat(started.replace("Z", "+00:00")).timestamp() * 1000) - 5000
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


async def poll_threads(
    ctx: dict[str, Any],
    source: str,
    stopped: Callable[[], bool],
    poll: Callable[[dict[str, Any]], Awaitable[None]],
    skip: Callable[[dict[str, Any]], bool] | None = None,
) -> None:
    skip_fn = skip or (lambda _thread: False)
    for thread in ctx["threads"].subscribed(source):
        if stopped():
            return
        if skip_fn(thread) or not polled(ctx, thread):
            continue
        try:
            await poll(thread)
            ctx["threads"].patch(thread["key"], {"pollError": None})
        except Exception as error:
            if stopped():
                return
            ctx["threads"].patch(thread["key"], {"pollError": str(error)})


async def pause(ms: int, signal: asyncio.Event | None = None) -> None:
    if signal and signal.is_set():
        return
    await asyncio.sleep(ms / 1000)