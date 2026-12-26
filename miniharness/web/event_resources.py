"""`$events` emit 帧的资源解析（对齐 gateway `eventResources` 子集）。"""
from __future__ import annotations

from typing import Any

__all__ = ["event_resources"]


def event_resources(event: str, args: list[Any]) -> list[dict] | None:
    if event == "api-session/added":
        row = args[0] if args else None
        if not isinstance(row, dict):
            return None
        session_id = row.get("sessionId")
        if not isinstance(session_id, str) or session_id == "":
            return None
        return [{"kind": "session", "id": session_id}]
    if event in ("api-session/removed", "api-session/status", "api-session/error",
                 "api-session/activity"):
        session_id = args[0] if args else None
        if not isinstance(session_id, str) or session_id == "":
            return None
        return [{"kind": "session", "id": session_id}]
    if event in ("deepseek-account/session-expired", "deepseek-account/model-sign-in-required",
                 "schedule/changed", "plugin-manager/changed",
                 "permission-presets/catalog-changed"):
        return [{"kind": "global"}]
    if event in ("settings/document-updated", "credentials/record-updated",
                 "credentials/reference-updated"):
        return [{"kind": "global"}]
    if event.startswith("approval/") or event.startswith("user-questions/"):
        agent_id = args[0] if args else None
        if isinstance(agent_id, str) and agent_id:
            return [{"kind": "session", "id": agent_id}]
        return None
    return [{"kind": "global"}]