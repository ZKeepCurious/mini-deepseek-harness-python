"""工作区持久化：legacy `workspaces.json` 与 storage-domain `workspace.json` v3。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Literal

from ..core.home_paths import dsh_home_path, expand_home_path

WORKSPACE_UNIT_VERSION = 3

__all__ = [
    "WORKSPACE_UNIT_VERSION",
    "LoadedWorkspaceRegistry",
    "default_storage_root",
    "domain_unit_path",
    "load_workspace_registry",
    "save_workspace_registry",
]


@dataclass
class LoadedWorkspaceRegistry:
    mode: Literal["legacy", "domain_v3"]
    records: dict[str, dict]
    order: list[str]
    archived_session_ids: list[str]
    pinned_session_ids: list[str]
    default_workspace_id: str | None
    environments: dict[str, dict]
    legacy_file: str
    domain_file: str


def default_storage_root() -> str:
    return expand_home_path(dsh_home_path("storages"))


def domain_unit_path(storage_root: str | None = None) -> str:
    root = expand_home_path(storage_root or default_storage_root())
    return os.path.join(root, "workspace.json")


def _main_directory(env_record: dict) -> str:
    resources = env_record.get("resources")
    if not isinstance(resources, list) or not resources:
        raise ValueError("environment resources must contain at least one directory")
    first = resources[0]
    if not isinstance(first, dict) or first.get("kind") != "dir":
        raise ValueError("environment main resource must be a dir")
    path = first.get("path")
    if not isinstance(path, str) or path == "":
        raise ValueError("environment main directory path must be a non-empty string")
    return path


def _load_legacy(path: str, *, domain_file: str) -> LoadedWorkspaceRegistry:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("workspace registry must be a JSON object")
    records = {row["id"]: row for row in data.get("workspaces", []) if isinstance(row, dict)}
    order = data.get("order")
    if isinstance(order, list):
        known = [wid for wid in order if isinstance(wid, str) and wid in records]
        rest = [wid for wid in records if wid not in known]
        ordered = known + rest
    else:
        ordered = list(records.keys())
    archived = [sid for sid in (data.get("archivedSessionIds") or []) if isinstance(sid, str)]
    pinned = [sid for sid in (data.get("pinnedSessionIds") or []) if isinstance(sid, str)]
    default_id = data.get("defaultWorkspaceId")
    default_workspace_id = default_id if isinstance(default_id, str) else None
    return LoadedWorkspaceRegistry(
        mode="legacy",
        records=records,
        order=ordered,
        archived_session_ids=archived,
        pinned_session_ids=pinned,
        default_workspace_id=default_workspace_id,
        environments={},
        legacy_file=os.path.abspath(path),
        domain_file=os.path.abspath(domain_file),
    )


def _load_domain_v3(path: str, *, legacy_file: str) -> LoadedWorkspaceRegistry:
    with open(path, encoding="utf-8") as handle:
        document = json.load(handle)
    if not isinstance(document, dict):
        raise ValueError("workspace unit must be a JSON object")
    unit = document.get("unit")
    if not isinstance(unit, dict) or unit.get("name") != "workspace":
        raise ValueError("workspace unit header is missing or foreign")
    if int(unit.get("version", -1)) != WORKSPACE_UNIT_VERSION:
        raise ValueError("workspace unit version must be 3")
    global_state = document.get("global")
    if not isinstance(global_state, dict):
        raise ValueError("workspace unit global state must be an object")
    tables = document.get("tables")
    if not isinstance(tables, dict):
        raise ValueError("workspace unit tables must be an object")
    workspaces = tables.get("workspaces")
    environments = tables.get("environments")
    if not isinstance(workspaces, dict) or not isinstance(environments, dict):
        raise ValueError("workspace unit workspaces/environments must be objects")

    records: dict[str, dict] = {}
    for workspace_id, row in workspaces.items():
        if not isinstance(workspace_id, str) or not isinstance(row, dict):
            continue
        env_id = row.get("defaultEnvironmentId")
        if not isinstance(env_id, str):
            raise ValueError(f'workspace "{workspace_id}" missing defaultEnvironmentId')
        env = environments.get(env_id)
        if not isinstance(env, dict):
            raise ValueError(f'workspace "{workspace_id}" environment "{env_id}" is missing')
        path = _main_directory(env)
        records[workspace_id] = {
            "id": workspace_id,
            "path": path,
            "title": row["title"],
            "sessionIds": list(row.get("sessionIds") or []),
            "createdAt": row["createdAt"],
            "updatedAt": row.get("updatedAt", row["createdAt"]),
            "defaultEnvironmentId": env_id,
        }

    order_raw = global_state.get("workspaceIds")
    if isinstance(order_raw, list):
        order = [wid for wid in order_raw if isinstance(wid, str) and wid in records]
        order.extend(wid for wid in records if wid not in order)
    else:
        order = list(records.keys())

    default_id = global_state.get("defaultWorkspaceId")
    return LoadedWorkspaceRegistry(
        mode="domain_v3",
        records=records,
        order=order,
        archived_session_ids=[
            sid for sid in (global_state.get("archivedSessionIds") or [])
            if isinstance(sid, str)
        ],
        pinned_session_ids=[
            sid for sid in (global_state.get("pinnedSessionIds") or [])
            if isinstance(sid, str)
        ],
        default_workspace_id=default_id if isinstance(default_id, str) else None,
        environments={key: value for key, value in environments.items() if isinstance(value, dict)},
        legacy_file=os.path.abspath(legacy_file),
        domain_file=os.path.abspath(path),
    )


def load_workspace_registry(
    *,
    legacy_file: str,
    storage_root: str | None = None,
) -> LoadedWorkspaceRegistry:
    domain_file = domain_unit_path(storage_root)
    if os.path.isfile(domain_file):
        return _load_domain_v3(domain_file, legacy_file=legacy_file)
    if os.path.isfile(legacy_file):
        return _load_legacy(legacy_file, domain_file=domain_file)
    return LoadedWorkspaceRegistry(
        mode="legacy",
        records={},
        order=[],
        archived_session_ids=[],
        pinned_session_ids=[],
        default_workspace_id=None,
        environments={},
        legacy_file=os.path.abspath(legacy_file),
        domain_file=os.path.abspath(domain_file),
    )


def _write_json_atomic(path: str, payload: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temp, path)


def save_workspace_registry(loaded: LoadedWorkspaceRegistry) -> None:
    if loaded.mode == "legacy":
        payload = {
            "workspaces": [loaded.records[wid] for wid in loaded.order if wid in loaded.records],
            "order": list(loaded.order),
            "archivedSessionIds": list(loaded.archived_session_ids),
            "pinnedSessionIds": list(loaded.pinned_session_ids),
            "defaultWorkspaceId": loaded.default_workspace_id,
        }
        _write_json_atomic(loaded.legacy_file, payload)
        return

    workspaces_table: dict[str, Any] = {}
    environments_table: dict[str, Any] = dict(loaded.environments)
    for workspace_id in loaded.order:
        row = loaded.records.get(workspace_id)
        if row is None:
            continue
        env_id = row.get("defaultEnvironmentId")
        if not isinstance(env_id, str):
            env_id = f"{workspace_id}-env"
        path = row["path"]
        created_at = row["createdAt"]
        updated_at = row.get("updatedAt", created_at)
        environments_table[env_id] = {
            "resources": [{"kind": "dir", "path": path}],
            "createdAt": created_at,
            "updatedAt": environments_table.get(env_id, {}).get("createdAt", created_at),
        }
        workspaces_table[workspace_id] = {
            "title": row["title"],
            "defaultEnvironmentId": env_id,
            "sessionIds": list(row.get("sessionIds") or []),
            "createdAt": created_at,
            "updatedAt": updated_at,
        }
        row["defaultEnvironmentId"] = env_id

    global_state: dict[str, Any] = {
        "initialized": True,
        "workspaceIds": list(loaded.order),
        "archivedSessionIds": list(loaded.archived_session_ids),
        "pinnedSessionIds": list(loaded.pinned_session_ids),
    }
    if loaded.default_workspace_id:
        global_state["defaultWorkspaceId"] = loaded.default_workspace_id

    document = {
        "unit": {"name": "workspace", "version": WORKSPACE_UNIT_VERSION},
        "global": global_state,
        "tables": {
            "workspaces": workspaces_table,
            "environments": environments_table,
        },
    }
    _write_json_atomic(loaded.domain_file, document)