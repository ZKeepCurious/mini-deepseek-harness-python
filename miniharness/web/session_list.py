"""session/list 经 sessionQuery 枚举（对齐 session-controller/list.ts list）。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .api import WebApi

# 列表汇总工作片（毫秒）；大列表时定期 `sleep(0)` 让出线程（上游 scheduler.yield）。
SESSION_LIST_WORK_SLICE_MS = 50


def assemble_session_list(api: WebApi) -> list[dict[str, Any]]:
    provider = api.ctx.get("sessionQuery")
    if provider is None:
        return _list_from_store_only(api)

    records = provider.list_sessions()
    items: list[dict[str, Any]] = []
    cold: list[dict[str, Any]] = []
    deadline = time.monotonic() + SESSION_LIST_WORK_SLICE_MS / 1000.0

    for record in records:
        header = record.get("header") or {}
        session_id = header.get("id")
        if not isinstance(session_id, str) or session_id == "":
            continue
        session = api.store.get(session_id)
        if session is not None:
            loop = api._agents.get(session_id)
            running = loop.status == "running" if loop is not None else False
            items.append(api._summary(session, running))
        elif header.get("cwd") is not None:
            cold.append(record)
        if time.monotonic() >= deadline:
            time.sleep(0)
            deadline = time.monotonic() + SESSION_LIST_WORK_SLICE_MS / 1000.0

    for record in cold:
        items.append(api._summarize_cold_record(record))
        if time.monotonic() >= deadline:
            time.sleep(0)
            deadline = time.monotonic() + SESSION_LIST_WORK_SLICE_MS / 1000.0

    items.sort(key=lambda item: item["updatedAt"], reverse=True)
    return items


def _list_from_store_only(api: WebApi) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for session in api.store.list():
        loop = api._agents.get(session.session_id)
        running = loop.status == "running" if loop is not None else False
        items.append(api._summary(session, running))
    items.sort(key=lambda item: item["updatedAt"], reverse=True)
    return items