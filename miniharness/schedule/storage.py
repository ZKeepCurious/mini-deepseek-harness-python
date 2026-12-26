"""Host 全局 Schedule 任务存储域（对齐 packages/schedule/schedule/src/storage.ts）。

权威存储 = `storage-domain` 表 `schedule.tasks`（key = ScheduleId，record =
ScheduleTask）。记录 schema 与上游 zod `scheduleTaskSchema` 等价：严格键集、
record 经 decodeScheduleRecord、status 缺省 active、lastDelivery/deliveryHistory
可选，并 refine「lastDelivery 必须等于历史最后一条回执」。坏记录使开域失败
（default invalid_records=None → 上游 malformed-unit.spec 语义）。
"""
from __future__ import annotations

import hashlib
from typing import Any

from ..storage import DomainSpec, define_domain, domain_table
from . import domain as _domain

__all__ = ["SCHEDULE_DOMAIN_VERSION", "schedule_domain", "schedule_task_schema"]

#: 当前 domain 格式版本（上游 storage.ts version 3）。
SCHEDULE_DOMAIN_VERSION = 3

_TASK_KEYS = frozenset({
    "sessionId", "record", "status", "lastDelivery", "deliveryHistory",
    "target", "involvedSessionIds", "createdAt", "updatedAt", "pendingDelivery",
})
_RECEIPT_KEYS = ("scheduledAt", "deliveredAt", "messageId", "targetSessionId")
_HISTORY_KEYS = ("records", "earlierRecordsUnavailable", "earlierRecordsPruned")


def _valid_instant(value: Any) -> bool:
    if not isinstance(value, str) or value.startswith("0000-"):
        return False
    if _domain._UTC_INSTANT.match(value) is None:
        return False
    return _domain._format_epoch_ms(_domain._epoch_from_canonical(value)) == value


def _valid_message_id(value: Any) -> bool:
    return isinstance(value, str) and value != "" and value.strip() == value


def _valid_receipt(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    core = ("scheduledAt", "deliveredAt", "messageId")
    if set(value) - set(_RECEIPT_KEYS):
        return False
    if not all(key in value for key in core):
        return False
    target_session = value.get("targetSessionId")
    if target_session is not None and (
            not isinstance(target_session, str) or target_session == ""):
        return False
    return (_valid_instant(value["scheduledAt"]) and _valid_instant(value["deliveredAt"])
            and _valid_message_id(value["messageId"]))


def _valid_delivery_record(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    if set(value) - set(_RECEIPT_KEYS) - {"prompt"}:
        return False
    if not _valid_receipt(value):
        return False
    if "prompt" in value and not isinstance(value["prompt"], str):
        return False
    return True


def _valid_history(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    if set(value) - set(_HISTORY_KEYS):
        return False
    if "records" not in value or "earlierRecordsUnavailable" not in value:
        return False
    if not isinstance(value["records"], list):
        return False
    if not isinstance(value["earlierRecordsUnavailable"], bool):
        return False
    if "earlierRecordsPruned" in value and not isinstance(value["earlierRecordsPruned"], bool):
        return False
    for record in value["records"]:
        if not _valid_delivery_record(record):
            return False
    identities = [record["messageId"] for record in value["records"]]
    return len(set(identities)) == len(identities)


def _latest_matches_last(task: dict) -> bool:
    history = task.get("deliveryHistory")
    if history is None:
        return True
    latest = history["records"][-1] if history["records"] else None
    last = task.get("lastDelivery")
    if latest is None:
        return last is None
    if last is None:
        return False
    return (latest["scheduledAt"] == last["scheduledAt"]
            and latest["deliveredAt"] == last["deliveredAt"]
            and latest["messageId"] == last["messageId"])


def _default_reserved_session_id(task_id: str) -> str:
    digest = hashlib.sha256(task_id.encode("utf-8")).hexdigest()
    return f"session-schedule-{digest}"


def _validate_create_spec(value: Any) -> dict:
    if not isinstance(value, dict):
        raise ValueError("schedule target create must be an object")
    if "destination" in value:
        if value.get("cwd") is not None:
            raise ValueError("schedule create cannot combine destination with cwd")
        destination = value["destination"]
        if not isinstance(destination, dict):
            raise ValueError("schedule destination must be an object")
        kind = destination.get("kind")
        if kind == "workspace":
            workspace_id = destination.get("workspaceId")
            if not isinstance(workspace_id, str) or workspace_id == "":
                raise ValueError("workspace destination requires workspaceId")
        elif kind == "directory":
            cwd = destination.get("cwd")
            if not isinstance(cwd, str) or cwd == "":
                raise ValueError("directory destination requires cwd")
        elif kind != "default":
            raise ValueError("schedule destination kind is invalid")
        create = {"destination": destination}
        preset = value.get("agentPreset")
        if preset is not None:
            if not isinstance(preset, str) or preset == "":
                raise ValueError("agentPreset must be a non-empty string")
            create["agentPreset"] = preset
        return create
    allowed = set(value) - {"cwd", "agentPreset"}
    if allowed:
        raise ValueError("legacy schedule create has unknown fields")
    create = {}
    cwd = value.get("cwd")
    if cwd is not None:
        if not isinstance(cwd, str) or cwd == "":
            raise ValueError("create cwd must be a non-empty string")
        create["cwd"] = cwd
    preset = value.get("agentPreset")
    if preset is not None:
        if not isinstance(preset, str) or preset == "":
            raise ValueError("agentPreset must be a non-empty string")
        create["agentPreset"] = preset
    return create


def _validate_target(task_id: str, value: Any) -> dict:
    if not isinstance(value, dict):
        raise ValueError("schedule target must be an object")
    kind = value.get("kind")
    if kind == "session":
        session_id = value.get("sessionId")
        if not isinstance(session_id, str) or session_id == "":
            raise ValueError("session target requires sessionId")
        return {"kind": "session", "sessionId": session_id}
    if kind in ("new_once", "new"):
        create = _validate_create_spec(value.get("create") or {})
        if kind == "new_once":
            session_id = value.get("sessionId")
            if session_id is None:
                session_id = _default_reserved_session_id(task_id)
            if not isinstance(session_id, str) or session_id == "":
                raise ValueError("new_once target requires sessionId")
            return {"kind": "new_once", "sessionId": session_id, "create": create}
        return {"kind": "new", "create": create}
    raise ValueError("schedule target kind is invalid")


def _binding_session_id(task_id: str, target: dict | None, legacy_session: Any) -> str:
    if target is not None:
        kind = target["kind"]
        if kind == "session":
            return target["sessionId"]
        if kind == "new_once":
            return target["sessionId"]
        return _default_reserved_session_id(task_id)
    if isinstance(legacy_session, str) and legacy_session != "":
        return legacy_session
    return _default_reserved_session_id(task_id)


def _validate_task(value: Any) -> dict:
    if not isinstance(value, dict):
        raise ValueError("schedule task must be an object")
    if set(value) - set(_TASK_KEYS):
        raise ValueError("schedule task contains unknown fields")
    if "record" not in value:
        raise ValueError("schedule task requires record")
    record = _domain.decode_schedule_record(value["record"])
    task_id = record["id"]
    saved_target = value.get("target")
    target = None
    if saved_target is not None:
        target = _validate_target(task_id, saved_target)
    legacy_session = value.get("sessionId")
    if saved_target is None and legacy_session is not None:
        if not isinstance(legacy_session, str) or legacy_session == "":
            raise ValueError(
                "schedule task sessionId must be a non-empty string when target is absent")
    session_id = _binding_session_id(task_id, target, legacy_session)
    status = value.get("status", "active")
    if status not in ("active", "inactive", "paused", "ended"):
        raise ValueError("schedule task status is invalid")
    normalized: dict = {"sessionId": session_id, "record": record, "status": status}
    if target is not None:
        normalized["target"] = target
    for key in ("involvedSessionIds", "createdAt", "updatedAt", "pendingDelivery"):
        if key in value:
            normalized[key] = value[key]
    if "lastDelivery" in value:
        if not _valid_receipt(value["lastDelivery"]):
            raise ValueError("schedule task lastDelivery must be a delivery receipt")
        normalized["lastDelivery"] = value["lastDelivery"]
    if "deliveryHistory" in value:
        if not _valid_history(value["deliveryHistory"]):
            raise ValueError("schedule task deliveryHistory must be a valid history")
        normalized["deliveryHistory"] = value["deliveryHistory"]
    if not _latest_matches_last(normalized):
        raise ValueError("Last delivery must match the latest saved delivery receipt")
    return normalized


class _StandardView:
    def __init__(self, validate: Any) -> None:
        self._validate = validate

    def validate(self, value: Any) -> dict:
        try:
            return {"value": self._validate(value)}
        except Exception as error:  # noqa: BLE001 - durable boundary normalizes
            return {"issues": [{"message": str(error)}]}


class _ValueSchema:
    """把一个纯校验函数包成 storage-domain 可消费的 schema（``~standard`` 协议）。"""

    def __init__(self, validate: Any) -> None:
        self._view = _StandardView(validate)

    def __getitem__(self, key: str) -> Any:
        if key != "~standard":
            raise KeyError(key)
        return self._view


schedule_task_schema = _ValueSchema(_validate_task)

#: 声明 `schedule` domain（单布局，version 3，可读 v1/v2 行；坏记录拒绝开域）。
schedule_domain = define_domain(DomainSpec(
    name="schedule",
    version=SCHEDULE_DOMAIN_VERSION,
    compatible_versions=(1, 2),
    tables={"tasks": domain_table(schedule_task_schema)},
))
