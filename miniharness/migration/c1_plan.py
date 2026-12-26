"""C1 离线规划：mini 布局 → workspace/schedule storage-domain v3 候选文档（纯函数）。"""

from __future__ import annotations

import copy
import hashlib
from typing import Any

from .c1_precheck import TARGET_SCHEDULE_DOMAIN_VERSION, TARGET_WORKSPACE_DOMAIN_VERSION

__all__ = [
    "build_schedule_unit_v3",
    "build_workspace_unit_v3_from_mini_registry",
    "default_reserved_session_id",
    "resolve_workspace_order",
]


def default_reserved_session_id(task_id: str) -> str:
    """对齐上游 `defaultSessionId`（UTF-8 SHA-256 十六进制）。"""
    digest = hashlib.sha256(task_id.encode("utf-8")).hexdigest()
    return f"session-schedule-{digest}"


def resolve_workspace_order(data: dict, *, records: dict[str, dict]) -> list[str]:
    order = data.get("order")
    if isinstance(order, list):
        known = [wid for wid in order if isinstance(wid, str) and wid in records]
        rest = [wid for wid in records if wid not in known]
        return known + rest
    return list(records.keys())


def _environment_id_for(workspace_id: str) -> str:
    return f"{workspace_id}-env"


def build_workspace_unit_v3_from_mini_registry(data: dict) -> dict[str, Any]:
    """将 mini `workspaces.json` 转为 workspace domain v3 单文件 unit 形态。"""
    rows = data.get("workspaces")
    if not isinstance(rows, list):
        raise ValueError("workspace registry workspaces must be an array")
    records: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("workspace row must be an object")
        workspace_id = row.get("id")
        path = row.get("path")
        title = row.get("title")
        if not isinstance(workspace_id, str) or workspace_id == "":
            raise ValueError("workspace id must be a non-empty string")
        if not isinstance(path, str) or path == "":
            raise ValueError(f'workspace "{workspace_id}" path must be a non-empty string')
        if not isinstance(title, str) or title == "":
            raise ValueError(f'workspace "{workspace_id}" title must be a non-empty string')
        session_ids = row.get("sessionIds")
        if not isinstance(session_ids, list):
            raise ValueError(f'workspace "{workspace_id}" sessionIds must be an array')
        records[workspace_id] = row

    workspace_ids = resolve_workspace_order(data, records=records)
    environments: dict[str, Any] = {}
    workspaces_table: dict[str, Any] = {}
    for workspace_id in workspace_ids:
        row = records[workspace_id]
        path = row["path"]
        created_at = row.get("createdAt")
        if not isinstance(created_at, str) or created_at == "":
            raise ValueError(f'workspace "{workspace_id}" createdAt must be a non-empty string')
        updated_at = row.get("updatedAt")
        if not isinstance(updated_at, str) or updated_at == "":
            updated_at = created_at
        env_id = _environment_id_for(workspace_id)
        environments[env_id] = {
            "resources": [{"kind": "dir", "path": path}],
            "createdAt": created_at,
            "updatedAt": created_at,
        }
        session_ids = row.get("sessionIds") or []
        workspaces_table[workspace_id] = {
            "title": row["title"],
            "defaultEnvironmentId": env_id,
            "sessionIds": [sid for sid in session_ids if isinstance(sid, str)],
            "createdAt": created_at,
            "updatedAt": updated_at,
        }

    global_state: dict[str, Any] = {
        "initialized": True,
        "workspaceIds": list(workspace_ids),
        "archivedSessionIds": [
            sid for sid in (data.get("archivedSessionIds") or [])
            if isinstance(sid, str)
        ],
        "pinnedSessionIds": [
            sid for sid in (data.get("pinnedSessionIds") or [])
            if isinstance(sid, str)
        ],
    }
    default_id = data.get("defaultWorkspaceId")
    if isinstance(default_id, str) and default_id != "":
        global_state["defaultWorkspaceId"] = default_id

    return {
        "unit": {"name": "workspace", "version": TARGET_WORKSPACE_DOMAIN_VERSION},
        "global": global_state,
        "tables": {
            "workspaces": workspaces_table,
            "environments": environments,
        },
    }


def _adopt_create_spec(create: Any, path_index: dict[str, list[str]]) -> dict[str, Any]:
    if not isinstance(create, dict):
        return {}
    if "destination" in create:
        return copy.deepcopy(create)
    cwd = create.get("cwd")
    if not isinstance(cwd, str) or cwd == "":
        return copy.deepcopy(create)
    owners = path_index.get(cwd, [])
    if len(owners) != 1:
        return copy.deepcopy(create)
    adopted: dict[str, Any] = {
        "destination": {"kind": "workspace", "workspaceId": owners[0]},
    }
    preset = create.get("agentPreset")
    if isinstance(preset, str) and preset != "":
        adopted["agentPreset"] = preset
    return adopted


def _upgrade_schedule_task_row(
    task_id: str,
    row: dict[str, Any],
    path_index: dict[str, list[str]],
) -> dict[str, Any]:
    task = copy.deepcopy(row)
    target = task.get("target")
    if isinstance(target, dict):
        kind = target.get("kind")
        create = target.get("create")
        if kind in ("new", "new_once") and isinstance(create, dict):
            adopted_create = _adopt_create_spec(create, path_index)
            if kind == "new_once":
                session_id = target.get("sessionId")
                if not isinstance(session_id, str) or session_id == "":
                    session_id = default_reserved_session_id(task_id)
                task["target"] = {
                    "kind": "new_once",
                    "sessionId": session_id,
                    "create": adopted_create,
                }
            else:
                task["target"] = {"kind": "new", "create": adopted_create}
        return task

    session_id = task.get("sessionId")
    if isinstance(session_id, str) and session_id != "":
        return task

    task["target"] = {
        "kind": "new_once",
        "sessionId": default_reserved_session_id(task_id),
        "create": {},
    }
    return task


def build_schedule_unit_v3(
    document: dict[str, Any] | None,
    *,
    path_index: dict[str, list[str]],
) -> dict[str, Any]:
    """schedule 单文件 unit → v3 候选；v1 行原样保留或按目录唯一匹配认领 workspace。"""
    tasks_out: dict[str, Any] = {}
    if document is not None:
        tables = document.get("tables")
        if isinstance(tables, dict):
            tasks = tables.get("tasks")
            if isinstance(tasks, dict):
                for task_id, row in tasks.items():
                    if not isinstance(task_id, str) or not isinstance(row, dict):
                        continue
                    tasks_out[task_id] = _upgrade_schedule_task_row(
                        task_id, row, path_index)

    status_map = {"inactive": "ended"}
    for task_id, row in tasks_out.items():
        status = row.get("status")
        if status in status_map:
            row["status"] = status_map[status]

    return {
        "unit": {"name": "schedule", "version": TARGET_SCHEDULE_DOMAIN_VERSION},
        "tables": {"tasks": tasks_out},
    }


def main_directory_index_from_workspace_unit(document: dict[str, Any]) -> dict[str, list[str]]:
    """主目录路径 → 工作区 ID 列表（供 schedule 认领）。"""
    index: dict[str, list[str]] = {}
    tables = document.get("tables")
    if not isinstance(tables, dict):
        return index
    workspaces = tables.get("workspaces")
    environments = tables.get("environments")
    if not isinstance(workspaces, dict) or not isinstance(environments, dict):
        return index
    for workspace_id, row in workspaces.items():
        if not isinstance(row, dict):
            continue
        env_id = row.get("defaultEnvironmentId")
        if not isinstance(env_id, str):
            continue
        env = environments.get(env_id)
        if not isinstance(env, dict):
            continue
        resources = env.get("resources")
        if not isinstance(resources, list) or not resources:
            continue
        first = resources[0]
        if isinstance(first, dict) and first.get("kind") == "dir":
            path = first.get("path")
            if isinstance(path, str) and path != "":
                index.setdefault(path, []).append(workspace_id)
    return index