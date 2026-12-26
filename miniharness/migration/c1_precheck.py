"""C1 只读预检：mini 工作区注册表 + schedule storage-domain（对齐 pilot §5 步骤 1–2）。"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any

from ..core.home_paths import dsh_home_path, expand_home_path
from ..schedule.storage import SCHEDULE_DOMAIN_VERSION, schedule_task_schema

_SCHEDULE_TASK_V1_KEYS = frozenset({
    "sessionId", "record", "status", "lastDelivery", "deliveryHistory",
})

TARGET_WORKSPACE_DOMAIN_VERSION = 3
TARGET_SCHEDULE_DOMAIN_VERSION = 3
MINI_WORKSPACE_LAYOUT = "mini-registry-v0"

__all__ = [
    "C1PrecheckReport",
    "backup_manifest",
    "default_c1_paths",
    "run_c1_precheck",
]


@dataclass
class C1PrecheckIssue:
    code: str
    message: str
    severity: str  # blocking | warning | info
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class C1PrecheckReport:
    ok: bool
    workspace_layout: str | None
    workspace_domain_version_current: int | None
    workspace_domain_version_target: int
    schedule_unit_version: int | None
    schedule_domain_version_target: int
    workspace_count: int
    schedule_task_count: int
    paths: dict[str, str]
    issues: list[C1PrecheckIssue] = field(default_factory=list)
    path_to_workspace_ids: dict[str, list[str]] = field(default_factory=dict)
    cwd_schedule_tasks: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "workspaceLayout": self.workspace_layout,
            "workspaceDomainVersionCurrent": self.workspace_domain_version_current,
            "workspaceDomainVersionTarget": self.workspace_domain_version_target,
            "scheduleUnitVersion": self.schedule_unit_version,
            "scheduleDomainVersionTarget": self.schedule_domain_version_target,
            "workspaceCount": self.workspace_count,
            "scheduleTaskCount": self.schedule_task_count,
            "paths": dict(self.paths),
            "issues": [
                {
                    "code": issue.code,
                    "message": issue.message,
                    "severity": issue.severity,
                    "details": dict(issue.details),
                }
                for issue in self.issues
            ],
            "pathToWorkspaceIds": {
                path: list(ids) for path, ids in self.path_to_workspace_ids.items()
            },
            "cwdScheduleTasks": list(self.cwd_schedule_tasks),
        }


def default_c1_paths(
    *,
    mini_harness_root: str | None = None,
    storage_root: str | None = None,
) -> dict[str, str]:
    mini_root = expand_home_path(mini_harness_root or os.path.join(os.path.expanduser("~"), ".miniharness"))
    storages = expand_home_path(storage_root or dsh_home_path("storages"))
    return {
        "miniHarnessRoot": mini_root,
        "workspaceRegistry": os.path.join(mini_root, "workspaces.json"),
        "storageRoot": storages,
        "scheduleUnit": os.path.join(storages, "schedule.json"),
    }


def _read_json_file(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_manifest(*paths: str) -> list[dict[str, str]]:
    """只读备份清单：存在文件 → `{path, sha256, bytes}`；缺失跳过。"""
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for path in paths:
        resolved = os.path.abspath(path)
        if resolved in seen or not os.path.isfile(resolved):
            continue
        seen.add(resolved)
        entries.append({
            "path": resolved,
            "sha256": _sha256_file(resolved),
            "bytes": str(os.path.getsize(resolved)),
        })
    return entries


def _issue(code: str, message: str, severity: str, **details: Any) -> C1PrecheckIssue:
    return C1PrecheckIssue(code, message, severity, details)


def _load_workspace_registry(path: str) -> tuple[dict | None, list[C1PrecheckIssue]]:
    issues: list[C1PrecheckIssue] = []
    if not os.path.isfile(path):
        issues.append(_issue(
            "workspace-registry-missing",
            "workspace registry file is absent (treated as empty)",
            "info",
            path=path,
        ))
        return None, issues
    try:
        data = _read_json_file(path)
    except (OSError, json.JSONDecodeError) as error:
        issues.append(_issue(
            "workspace-registry-unreadable",
            f"workspace registry cannot be read: {error}",
            "blocking",
            path=path,
        ))
        return None, issues
    if not isinstance(data, dict):
        issues.append(_issue(
            "workspace-registry-malformed",
            "workspace registry root must be an object",
            "blocking",
            path=path,
        ))
        return None, issues
    return data, issues


def _classify_workspace_layout(data: dict) -> str:
    workspaces = data.get("workspaces")
    if not isinstance(workspaces, list):
        return "invalid"
    for row in workspaces:
        if not isinstance(row, dict):
            return "invalid"
        if "defaultEnvironmentId" in row:
            return "upstream-workspace-v3"
        if "path" in row:
            return MINI_WORKSPACE_LAYOUT
    return MINI_WORKSPACE_LAYOUT if workspaces else MINI_WORKSPACE_LAYOUT


def _validate_mini_workspace_registry(data: dict) -> tuple[dict[str, list[str]], list[C1PrecheckIssue]]:
    issues: list[C1PrecheckIssue] = []
    path_index: dict[str, list[str]] = {}
    workspaces = data.get("workspaces")
    if not isinstance(workspaces, list):
        issues.append(_issue(
            "workspace-registry-malformed",
            "workspaces must be an array",
            "blocking",
        ))
        return path_index, issues

    records: dict[str, dict] = {}
    for index, row in enumerate(workspaces):
        if not isinstance(row, dict):
            issues.append(_issue(
                "workspace-record-invalid",
                f"workspaces[{index}] must be an object",
                "blocking",
            ))
            continue
        workspace_id = row.get("id")
        path = row.get("path")
        title = row.get("title")
        session_ids = row.get("sessionIds")
        if not isinstance(workspace_id, str) or workspace_id == "":
            issues.append(_issue(
                "workspace-id-invalid",
                f"workspaces[{index}] missing non-empty id",
                "blocking",
            ))
            continue
        if workspace_id in records:
            issues.append(_issue(
                "workspace-id-duplicate",
                f'duplicate workspace id "{workspace_id}"',
                "blocking",
                workspaceId=workspace_id,
            ))
        if not isinstance(path, str) or path == "":
            issues.append(_issue(
                "workspace-path-invalid",
                f'workspace "{workspace_id}" missing path',
                "blocking",
                workspaceId=workspace_id,
            ))
        elif not os.path.isabs(path):
            issues.append(_issue(
                "workspace-path-relative",
                f'workspace "{workspace_id}" path must be absolute',
                "blocking",
                workspaceId=workspace_id,
                path=path,
            ))
        else:
            path_index.setdefault(path, []).append(workspace_id)
        if not isinstance(title, str) or title == "":
            issues.append(_issue(
                "workspace-title-invalid",
                f'workspace "{workspace_id}" missing title',
                "blocking",
                workspaceId=workspace_id,
            ))
        if not isinstance(session_ids, list):
            issues.append(_issue(
                "workspace-sessions-invalid",
                f'workspace "{workspace_id}" sessionIds must be an array',
                "blocking",
                workspaceId=workspace_id,
            ))
        else:
            for sid in session_ids:
                if not isinstance(sid, str) or sid == "":
                    issues.append(_issue(
                        "workspace-session-id-invalid",
                        f'workspace "{workspace_id}" has invalid session id entry',
                        "blocking",
                        workspaceId=workspace_id,
                    ))
        records[workspace_id] = row

    order = data.get("order")
    if order is not None:
        if not isinstance(order, list):
            issues.append(_issue(
                "workspace-order-invalid",
                "order must be an array when present",
                "blocking",
            ))
        else:
            for workspace_id in order:
                if workspace_id not in records:
                    issues.append(_issue(
                        "workspace-order-unknown",
                        f'order references unknown workspace "{workspace_id}"',
                        "blocking",
                        workspaceId=workspace_id,
                    ))

    default_id = data.get("defaultWorkspaceId")
    if default_id is not None and default_id not in records:
        issues.append(_issue(
            "workspace-default-unknown",
            f'defaultWorkspaceId "{default_id}" is not in workspaces',
            "blocking",
            workspaceId=default_id,
        ))

    session_owner: dict[str, str] = {}
    for workspace_id, row in records.items():
        for sid in row.get("sessionIds") or []:
            if not isinstance(sid, str):
                continue
            previous = session_owner.get(sid)
            if previous is not None and previous != workspace_id:
                issues.append(_issue(
                    "session-multiple-owners",
                    f'session "{sid}" is listed in multiple workspaces',
                    "blocking",
                    sessionId=sid,
                    workspaceIds=[previous, workspace_id],
                ))
            else:
                session_owner[sid] = workspace_id

    archived = data.get("archivedSessionIds") or []
    pinned = data.get("pinnedSessionIds") or []
    if isinstance(archived, list) and isinstance(pinned, list):
        overlap = set(archived) & set(pinned)
        for sid in overlap:
            issues.append(_issue(
                "session-archived-and-pinned",
                f'session "{sid}" is both archived and pinned',
                "blocking",
                sessionId=sid,
            ))

    for path, ids in path_index.items():
        if len(ids) > 1:
            issues.append(_issue(
                "workspace-path-shared",
                "multiple workspaces share the same path (allowed; webhook must disambiguate by id)",
                "warning",
                path=path,
                workspaceIds=ids,
            ))

    return path_index, issues


def _load_schedule_unit(path: str) -> tuple[dict | None, int | None, list[C1PrecheckIssue]]:
    issues: list[C1PrecheckIssue] = []
    if not os.path.isfile(path):
        issues.append(_issue(
            "schedule-unit-missing",
            "schedule storage unit is absent (treated as empty)",
            "info",
            path=path,
        ))
        return None, None, issues
    try:
        document = _read_json_file(path)
    except (OSError, json.JSONDecodeError) as error:
        issues.append(_issue(
            "schedule-unit-unreadable",
            f"schedule unit cannot be read: {error}",
            "blocking",
            path=path,
        ))
        return None, None, issues
    if not isinstance(document, dict):
        issues.append(_issue(
            "schedule-unit-malformed",
            "schedule unit root must be an object",
            "blocking",
            path=path,
        ))
        return None, None, issues
    unit = document.get("unit")
    version = None
    if isinstance(unit, dict) and isinstance(unit.get("version"), int):
        version = unit["version"]
    tables = document.get("tables")
    if tables is not None and not isinstance(tables, dict):
        issues.append(_issue(
            "schedule-tables-malformed",
            "schedule tables must be an object",
            "blocking",
        ))
        return document, version, issues
    return document, version, issues


def _scan_schedule_tasks(
    document: dict | None,
    path_index: dict[str, list[str]],
) -> tuple[int, list[dict], list[C1PrecheckIssue]]:
    issues: list[C1PrecheckIssue] = []
    cwd_tasks: list[dict] = []
    if document is None:
        return 0, cwd_tasks, issues
    tables = document.get("tables") or {}
    tasks = tables.get("tasks") if isinstance(tables, dict) else None
    if tasks is None:
        return 0, cwd_tasks, issues
    if not isinstance(tasks, dict):
        issues.append(_issue(
            "schedule-tasks-malformed",
            "schedule.tasks must be an object",
            "blocking",
        ))
        return 0, cwd_tasks, issues

    count = 0
    for task_id, row in tasks.items():
        if not isinstance(task_id, str):
            continue
        count += 1
        if not isinstance(row, dict):
            issues.append(_issue(
                "schedule-task-invalid",
                f'schedule task "{task_id}" must be an object',
                "blocking",
                taskId=task_id,
            ))
            continue
        extra_keys = set(row) - set(_SCHEDULE_TASK_V1_KEYS)
        v3_shaped = "target" in row or bool(extra_keys - {"target", "create", "workspaceId", "cwd"})
        if v3_shaped:
            issues.append(_issue(
                "schedule-task-v3-shaped",
                f'schedule task "{task_id}" uses post-v1 fields (migration must rewrite)',
                "info",
                taskId=task_id,
                keys=sorted(row),
            ))
        else:
            result = schedule_task_schema["~standard"].validate(row)
            if "issues" in result:
                issues.append(_issue(
                    "schedule-task-schema",
                    f'schedule task "{task_id}" failed current host schema validation',
                    "blocking",
                    taskId=task_id,
                    issues=result["issues"],
                ))
                continue
        cwd = _extract_cwd_from_task(row)
        if cwd is None:
            continue
        owners = path_index.get(cwd, [])
        entry = {"taskId": task_id, "cwd": cwd, "workspaceIds": owners}
        cwd_tasks.append(entry)
        if not owners:
            issues.append(_issue(
                "schedule-cwd-unmapped",
                f'schedule task "{task_id}" names cwd with no matching workspace path',
                "blocking",
                **entry,
            ))
        elif len(owners) > 1:
            issues.append(_issue(
                "schedule-cwd-ambiguous",
                f'schedule task "{task_id}" cwd matches multiple workspaces',
                "blocking",
                **entry,
            ))

        target = row.get("target")
        if isinstance(target, dict) and target.get("kind") == "new":
            create = target.get("create") or {}
            if isinstance(create, dict) and create.get("cwd"):
                issues.append(_issue(
                    "schedule-target-cwd-legacy",
                    f'schedule task "{task_id}" uses directory create target (needs v3 workspace migration rule)',
                    "warning",
                    taskId=task_id,
                ))

    return count, cwd_tasks, issues


def _extract_cwd_from_task(row: dict) -> str | None:
    target = row.get("target")
    if isinstance(target, dict):
        create = target.get("create")
        if isinstance(create, dict):
            cwd = create.get("cwd")
            if isinstance(cwd, str) and cwd != "":
                return cwd
    create = row.get("create")
    if isinstance(create, dict):
        cwd = create.get("cwd")
        if isinstance(cwd, str) and cwd != "":
            return cwd
    record = row.get("record")
    if isinstance(record, dict):
        cwd = record.get("cwd")
        if isinstance(cwd, str) and cwd != "":
            return cwd
    return None


def run_c1_precheck(
    *,
    mini_harness_root: str | None = None,
    storage_root: str | None = None,
    workspace_registry_path: str | None = None,
    schedule_unit_path: str | None = None,
) -> C1PrecheckReport:
    """只读识别；有 blocking 问题时 `ok` 为 False，不写任何存储。"""
    paths = default_c1_paths(mini_harness_root=mini_harness_root, storage_root=storage_root)
    registry_path = workspace_registry_path or paths["workspaceRegistry"]
    schedule_path = schedule_unit_path or paths["scheduleUnit"]
    issues: list[C1PrecheckIssue] = []

    workspace_data, workspace_load_issues = _load_workspace_registry(registry_path)
    issues.extend(workspace_load_issues)

    layout: str | None = None
    path_index: dict[str, list[str]] = {}
    workspace_count = 0
    if workspace_data is not None:
        layout = _classify_workspace_layout(workspace_data)
        if layout == "invalid":
            issues.append(_issue(
                "workspace-layout-unknown",
                "workspace registry layout is not recognized",
                "blocking",
            ))
        elif layout == MINI_WORKSPACE_LAYOUT:
            workspace_count = len(workspace_data.get("workspaces") or [])
            path_index, registry_issues = _validate_mini_workspace_registry(workspace_data)
            issues.extend(registry_issues)
            if layout == MINI_WORKSPACE_LAYOUT:
                issues.append(_issue(
                    "workspace-upgrade-required",
                    f"workspace data uses {MINI_WORKSPACE_LAYOUT}; target domain v"
                    f"{TARGET_WORKSPACE_DOMAIN_VERSION} with environments",
                    "info",
                    currentLayout=layout,
                ))
        elif layout == "upstream-workspace-v3":
            workspace_count = len(workspace_data.get("workspaces") or [])
            issues.append(_issue(
                "workspace-already-v3-shaped",
                "workspace registry already carries defaultEnvironmentId (upstream v3 shape)",
                "info",
            ))

    workspace_current = (
        TARGET_WORKSPACE_DOMAIN_VERSION if layout == "upstream-workspace-v3" else None
    )

    schedule_doc, schedule_version, schedule_load_issues = _load_schedule_unit(schedule_path)
    issues.extend(schedule_load_issues)
    if schedule_version is not None and schedule_version != TARGET_SCHEDULE_DOMAIN_VERSION:
        issues.append(_issue(
            "schedule-version-gap",
            f"schedule unit version {schedule_version} will need migration to v"
            f"{TARGET_SCHEDULE_DOMAIN_VERSION}",
            "info",
            currentVersion=schedule_version,
            expectedMiniVersion=SCHEDULE_DOMAIN_VERSION,
        ))
    task_count, cwd_tasks, schedule_issues = _scan_schedule_tasks(schedule_doc, path_index)
    issues.extend(schedule_issues)

    blocking = any(issue.severity == "blocking" for issue in issues)
    return C1PrecheckReport(
        ok=not blocking,
        workspace_layout=layout,
        workspace_domain_version_current=workspace_current,
        workspace_domain_version_target=TARGET_WORKSPACE_DOMAIN_VERSION,
        schedule_unit_version=schedule_version,
        schedule_domain_version_target=TARGET_SCHEDULE_DOMAIN_VERSION,
        workspace_count=workspace_count,
        schedule_task_count=task_count,
        paths={
            "workspaceRegistry": os.path.abspath(registry_path),
            "scheduleUnit": os.path.abspath(schedule_path),
            "storageRoot": paths["storageRoot"],
        },
        issues=issues,
        path_to_workspace_ids=path_index,
        cwd_schedule_tasks=cwd_tasks,
    )