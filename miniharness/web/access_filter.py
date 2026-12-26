"""RemoteAccess 列表/流帧过滤（`allows`）。"""
from __future__ import annotations

from typing import Any

from ..invocation_context import current_invocation

__all__ = [
    "filter_session_list_items",
    "filter_session_search_items",
    "filter_workspace_baseline_frame",
    "filter_workspace_follow_frame",
    "resource_allows",
]


def _non_owner() -> bool:
    invocation = current_invocation()
    if invocation is None:
        return False
    return invocation.principal.get("kind") not in (None, "owner")


def resource_allows(service: Any, resource: dict) -> bool:
    if service is None or not _non_owner():
        return True
    return bool(service.allows(resource))


def filter_session_list_items(service: Any, items: list[dict]) -> list[dict]:
    if not _non_owner():
        return items
    return [
        item for item in items
        if isinstance(item.get("sessionId"), str)
        and resource_allows(service, {"kind": "session", "id": item["sessionId"]})
    ]


def filter_session_search_items(service: Any, items: list[dict]) -> list[dict]:
    return filter_session_list_items(service, items)


def filter_workspace_baseline_frame(service: Any, frame: dict) -> dict:
    if not _non_owner() or service is None:
        return frame
    value = frame.get("value")
    if not isinstance(value, dict):
        return frame
    items = value.get("items")
    if not isinstance(items, list):
        return frame
    filtered = [
        entry for entry in items
        if isinstance(entry, dict)
        and isinstance(entry.get("workspaceId"), str)
        and resource_allows(service, {"kind": "workspace", "id": entry["workspaceId"]})
    ]
    return {**frame, "value": {**value, "items": filtered}}


def filter_workspace_follow_frame(service: Any, frame: dict) -> bool:
    if not _non_owner() or service is None:
        return True
    kind = frame.get("type")
    if kind == "baseline":
        return True
    if kind == "upsert":
        workspace = frame.get("workspace") or {}
        wid = workspace.get("workspaceId")
        if isinstance(wid, str) and wid:
            return resource_allows(service, {"kind": "workspace", "id": wid})
        return False
    if kind == "remove":
        wid = frame.get("workspaceId")
        if isinstance(wid, str) and wid:
            return resource_allows(service, {"kind": "workspace", "id": wid})
        return False
    if kind in ("order", "archived", "pinned", "environment", "environmentRemoved"):
        return resource_allows(service, {"kind": "global"})
    return True