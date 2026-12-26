"""Host 全局 Schedule 管理面（对齐 packages/schedule/schedule/src/index.ts 管理 API）。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from .delivery_target import delivery_binding_session_id
from .storage import schedule_task_schema
from .target_rules import assert_target_writeable
from .update import create_schedule_record, update_schedule_record

__all__ = [
    "catalog_entry",
    "compare_entries",
    "involved_session_ids",
    "public_target",
    "resolve_list_page",
    "revised_at",
    "revised_task",
]

DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 500


def _validated_task_row(row: dict) -> dict:
    parsed = schedule_task_schema["~standard"].validate(row)
    if "issues" in parsed:
        raise ValueError(parsed["issues"][0]["message"])
    return parsed["value"]


def public_target(stored: dict | None) -> dict | None:
    if stored is None:
        return None
    if stored.get("kind") == "session":
        return stored
    create = stored.get("create")
    if create is None:
        return stored
    return {**stored, "create": dict(create)}


def _wire_status(status: str) -> str:
    if status == "inactive":
        return "ended"
    return status


def catalog_entry(task: dict, *, runtime: Any | None = None) -> dict:
    """ScheduleCatalogEntry 线格式（对齐 index.ts entry）。"""
    record = task["record"]
    target = public_target(task.get("target"))
    status = _wire_status(task.get("status", "active"))
    entry = {
        **record,
        "sessionId": delivery_binding_session_id(task),
        "involvedSessionIds": list(task.get("involvedSessionIds") or []),
        "status": status,
    }
    if target is not None:
        entry["target"] = target
    for key in ("createdAt", "updatedAt", "lastDelivery"):
        if task.get(key) is not None:
            entry[key] = task[key]
    if runtime is not None:
        floor = getattr(runtime, "delivery_floor_end", None)
        if callable(floor):
            end_ms = floor(task)
            if end_ms is not None:
                entry["deliveryFloorEndsAt"] = datetime.fromtimestamp(
                    end_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return entry


def compare_entries(left: dict, right: dict) -> int:
    """active 优先，其次 scheduledAt / 最近活动（对齐 compareEntries）。"""
    def rank(status: str) -> int:
        if status == "active":
            return 0
        if status in ("paused",):
            return 1
        return 2

    ls, rs = rank(left.get("status", "")), rank(right.get("status", ""))
    if ls != rs:
        return ls - rs
    if left.get("status") == "active" and right.get("status") == "active":
        if left["scheduledAt"] != right["scheduledAt"]:
            return -1 if left["scheduledAt"] < right["scheduledAt"] else 1
        if left["id"] == right["id"]:
            return 0
        return -1 if left["id"] < right["id"] else 1
    def recent(entry: dict) -> str:
        for key in ("lastDelivery", "updatedAt", "createdAt", "scheduledAt"):
            val = entry.get(key)
            if isinstance(val, dict):
                val = val.get("deliveredAt")
            if isinstance(val, str):
                return val
        return entry["scheduledAt"]

    rl, rr = recent(left), recent(right)
    if rl != rr:
        return -1 if rl < rr else 1
    if left["id"] == right["id"]:
        return 0
    return -1 if left["id"] < right["id"] else 1


def resolve_list_page(request: dict) -> tuple[int, int]:
    limit = request.get("limit", DEFAULT_LIST_LIMIT)
    offset = request.get("offset", 0)
    if (not isinstance(limit, int) or isinstance(limit, bool)
            or limit < 1 or limit > MAX_LIST_LIMIT
            or not isinstance(offset, int) or isinstance(offset, bool)
            or offset < 0):
        from .domain import ScheduleInputError
        raise ScheduleInputError(
            "invalid_rule",
            f"limit must be 1-{MAX_LIST_LIMIT} and offset must be a non-negative integer.")
    return limit, offset


def involved_session_ids(actor_session_id: str | None, target: dict,
                         previous: list[str] | None) -> list[str]:
    ids = set(previous or [])
    if actor_session_id:
        ids.add(actor_session_id)
    if target.get("kind") != "new":
        sid = target.get("sessionId")
        if isinstance(sid, str) and sid:
            ids.add(sid)
    return sorted(ids)


def revised_at(task: dict, now_ms: int) -> str:
    prior = task.get("updatedAt")
    if prior is None:
        base = now_ms
    else:
        parsed = datetime.fromisoformat(prior.replace("Z", "+00:00"))
        base = max(now_ms, int(parsed.timestamp() * 1000) + 1)
    return datetime.fromtimestamp(base / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def revised_task(current: dict, patch: dict, target: dict | None,
                 actor_session_id: str | None, now_ms: int) -> dict:
    """一次原子 edit（对齐 revisedTask）。"""
    current_target = current.get("target") or {
        "kind": "new_once",
        "sessionId": f"session-schedule-{current['record']['id']}",
        "create": {},
    }
    next_target = target if (target is not None and target != current_target) else current_target
    record = update_schedule_record(
        current["record"], patch, now_ms, resume=patch.get("active") is True)
    changed_rule = record != current["record"]
    status = current.get("status", "active")
    if patch.get("active") is False:
        status = "paused"
    elif patch.get("active") is True or (changed_rule and status in ("ended", "inactive")):
        status = "active"
    updated = {
        **current,
        "record": record,
        "target": next_target,
        "involvedSessionIds": involved_session_ids(
            actor_session_id, next_target, current.get("involvedSessionIds")),
        "status": status,
        "updatedAt": revised_at(current, now_ms),
    }
    if changed_rule or target is not None:
        updated.pop("pendingDelivery", None)
    return _validated_task_row(updated)


async def resolve_target_request(ctx: Any, task_id: str,
                                 request: dict | None) -> dict:
    """默认 new_once；对齐 resolveTarget 的 session/new_once/new。"""
    if request is None:
        request = {"kind": "new_once"}
    kind = request.get("kind")
    if kind == "session":
        return assert_target_writeable(ctx, task_id, {
            "kind": "session",
            "sessionId": request["sessionId"],
        })
    if kind == "new_once":
        session_id = request.get("sessionId") or f"session-{uuid.uuid4()}"
        create = request.get("create") or {}
        return assert_target_writeable(ctx, task_id, {
            "kind": "new_once",
            "sessionId": session_id,
            "create": create,
        })
    if kind == "new":
        return assert_target_writeable(ctx, task_id, {
            "kind": "new",
            "create": request.get("create") or {},
        })
    from .domain import ScheduleInputError
    raise ScheduleInputError("invalid_rule", f"unknown schedule target kind {kind!r}")


def new_task_row(record: dict, target: dict, now_ms: int,
                 actor_session_id: str | None) -> dict:
    created = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    row = {
        "record": record,
        "target": target,
        "status": "active",
        "involvedSessionIds": involved_session_ids(actor_session_id, target, []),
        "createdAt": created,
        "updatedAt": created,
        "deliveryHistory": {
            "records": [],
            "earlierRecordsUnavailable": False,
            "earlierRecordsPruned": False,
        },
    }
    return _validated_task_row(row)