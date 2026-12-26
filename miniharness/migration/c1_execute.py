"""C1 迁移执行：在隔离候选上生成 v3 域，校验后原子提交（须先通过只读预检）。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

from .c1_plan import (
    build_schedule_unit_v3,
    build_workspace_unit_v3_from_mini_registry,
    main_directory_index_from_workspace_unit,
)
from .c1_precheck import backup_manifest, default_c1_paths, run_c1_precheck

MIGRATION_DIR_NAME = ".migration-c1"
JOURNAL_FILE = "journal.json"
PHASE_PREPARED = "prepared"
PHASE_COMMITTED = "committed"

__all__ = [
    "C1MigrationError",
    "C1PrepareResult",
    "commit_c1_migration",
    "migration_c1_dir",
    "prepare_c1_migration",
]


class C1MigrationError(Exception):
    """预检失败、校验不符或阶段非法时抛出。"""


@dataclass
class C1PrepareResult:
    report: Any
    candidate_dir: str
    journal_path: str
    workspace_candidate: str
    schedule_candidate: str
    backup_manifest: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidateDir": self.candidate_dir,
            "journalPath": self.journal_path,
            "workspaceCandidate": self.workspace_candidate,
            "scheduleCandidate": self.schedule_candidate,
            "backupManifest": list(self.backup_manifest),
            "precheckOk": bool(self.report.ok),
        }


def migration_c1_dir(storage_root: str) -> str:
    return os.path.join(os.path.abspath(storage_root), MIGRATION_DIR_NAME)


def _write_json_atomic(path: str, payload: Any) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temp, path)


def _read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def prepare_c1_migration(
    *,
    mini_harness_root: str | None = None,
    storage_root: str | None = None,
    workspace_registry_path: str | None = None,
    schedule_unit_path: str | None = None,
) -> C1PrepareResult:
    paths = default_c1_paths(
        mini_harness_root=mini_harness_root,
        storage_root=storage_root,
    )
    registry_path = workspace_registry_path or paths["workspaceRegistry"]
    schedule_path = schedule_unit_path or paths["scheduleUnit"]
    storage = paths["storageRoot"]

    report = run_c1_precheck(
        mini_harness_root=mini_harness_root,
        storage_root=storage,
        workspace_registry_path=registry_path,
        schedule_unit_path=schedule_path,
    )
    if not report.ok:
        blocking = [issue for issue in report.issues if issue.severity == "blocking"]
        raise C1MigrationError(
            f"C1 precheck blocked migration ({len(blocking)} blocking issue(s))")

    workspace_source: dict[str, Any] | None = None
    if os.path.isfile(registry_path):
        workspace_source = _read_json(registry_path)
        if not isinstance(workspace_source, dict):
            raise C1MigrationError("workspace registry must be a JSON object")
        workspace_doc = build_workspace_unit_v3_from_mini_registry(workspace_source)
    else:
        workspace_doc = build_workspace_unit_v3_from_mini_registry({
            "workspaces": [],
            "archivedSessionIds": [],
            "pinnedSessionIds": [],
        })

    path_index = main_directory_index_from_workspace_unit(workspace_doc)
    schedule_source = _read_json(schedule_path) if os.path.isfile(schedule_path) else None
    if schedule_source is not None and not isinstance(schedule_source, dict):
        raise C1MigrationError("schedule unit must be a JSON object")
    schedule_doc = build_schedule_unit_v3(schedule_source, path_index=path_index)

    root = migration_c1_dir(storage)
    candidate_dir = os.path.join(root, "candidate")
    workspace_candidate = os.path.join(candidate_dir, "workspace.json")
    schedule_candidate = os.path.join(candidate_dir, "schedule.json")
    _write_json_atomic(workspace_candidate, workspace_doc)
    _write_json_atomic(schedule_candidate, schedule_doc)

    source_manifest = backup_manifest(registry_path, schedule_path)
    candidate_manifest = backup_manifest(workspace_candidate, schedule_candidate)
    journal_path = os.path.join(root, JOURNAL_FILE)
    journal = {
        "phase": PHASE_PREPARED,
        "source": {
            "workspaceRegistry": os.path.abspath(registry_path),
            "scheduleUnit": os.path.abspath(schedule_path),
        },
        "candidate": {
            "workspaceUnit": os.path.abspath(workspace_candidate),
            "scheduleUnit": os.path.abspath(schedule_candidate),
        },
        "liveAfterCommit": {
            "workspaceUnit": os.path.join(os.path.abspath(storage), "workspace.json"),
            "scheduleUnit": os.path.join(os.path.abspath(storage), "schedule.json"),
            "workspaceRegistryArchive": os.path.abspath(registry_path) + ".pre-c1",
        },
        "sourceManifest": source_manifest,
        "candidateManifest": candidate_manifest,
    }
    _write_json_atomic(journal_path, journal)

    return C1PrepareResult(
        report=report,
        candidate_dir=candidate_dir,
        journal_path=journal_path,
        workspace_candidate=workspace_candidate,
        schedule_candidate=schedule_candidate,
        backup_manifest=source_manifest + candidate_manifest,
    )


def _verify_manifest(paths: list[str], recorded: list[dict[str, str]]) -> None:
    live = {entry["path"]: entry for entry in backup_manifest(*paths)}
    for item in recorded:
        path = item.get("path")
        if path not in live:
            raise C1MigrationError(f"migration journal checksum missing file {path!r}")
        if live[path]["sha256"] != item.get("sha256"):
            raise C1MigrationError(f"migration journal checksum mismatch for {path!r}")


def commit_c1_migration(
    *,
    storage_root: str | None = None,
) -> dict[str, Any]:
    """将 prepared 候选发布到 storage 根；旧 `workspaces.json` 改名为 `.pre-c1`。"""
    paths = default_c1_paths(storage_root=storage_root)
    storage = paths["storageRoot"]
    root = migration_c1_dir(storage)
    journal_path = os.path.join(root, JOURNAL_FILE)
    if not os.path.isfile(journal_path):
        raise C1MigrationError("C1 migration journal is missing (run prepare first)")

    journal = _read_json(journal_path)
    if journal.get("phase") == PHASE_COMMITTED:
        raise C1MigrationError("C1 migration is already committed")
    if journal.get("phase") != PHASE_PREPARED:
        raise C1MigrationError(f"unexpected migration phase {journal.get('phase')!r}")

    source = journal.get("source") or {}
    candidate = journal.get("candidate") or {}
    live = journal.get("liveAfterCommit") or {}
    registry_path = source.get("workspaceRegistry", paths["workspaceRegistry"])
    schedule_source_path = source.get("scheduleUnit", paths["scheduleUnit"])
    workspace_candidate = candidate.get("workspaceUnit")
    schedule_candidate = candidate.get("scheduleUnit")
    workspace_live = live.get("workspaceUnit", os.path.join(storage, "workspace.json"))
    schedule_live = live.get("scheduleUnit", os.path.join(storage, "schedule.json"))
    registry_archive = live.get(
        "workspaceRegistryArchive", registry_path + ".pre-c1")

    if not isinstance(workspace_candidate, str) or not os.path.isfile(workspace_candidate):
        raise C1MigrationError("workspace candidate file is missing")
    if not isinstance(schedule_candidate, str) or not os.path.isfile(schedule_candidate):
        raise C1MigrationError("schedule candidate file is missing")

    source_paths = [path for path in (registry_path, schedule_source_path)
                    if isinstance(path, str) and os.path.isfile(path)]
    _verify_manifest(
        source_paths + [workspace_candidate, schedule_candidate],
        list(journal.get("sourceManifest") or [])
        + list(journal.get("candidateManifest") or []),
    )

    commit_manifest_before = backup_manifest(
        workspace_live,
        schedule_live,
        registry_path,
    )

    os.makedirs(os.path.dirname(workspace_live), exist_ok=True)
    with open(workspace_candidate, encoding="utf-8") as handle:
        workspace_body = handle.read()
    with open(schedule_candidate, encoding="utf-8") as handle:
        schedule_body = handle.read()

    temp_workspace = workspace_live + ".tmp"
    temp_schedule = schedule_live + ".tmp"
    with open(temp_workspace, "w", encoding="utf-8") as handle:
        handle.write(workspace_body)
    with open(temp_schedule, "w", encoding="utf-8") as handle:
        handle.write(schedule_body)
    os.replace(temp_workspace, workspace_live)
    os.replace(temp_schedule, schedule_live)

    if os.path.isfile(registry_path):
        if os.path.isfile(registry_archive):
            raise C1MigrationError(
                f"workspace registry archive already exists: {registry_archive}")
        os.replace(registry_path, registry_archive)

    journal["phase"] = PHASE_COMMITTED
    journal["commitManifestBefore"] = commit_manifest_before
    journal["commitManifestAfter"] = backup_manifest(
        workspace_live, schedule_live, registry_archive,
    )
    _write_json_atomic(journal_path, journal)

    return {
        "phase": PHASE_COMMITTED,
        "workspaceUnit": workspace_live,
        "scheduleUnit": schedule_live,
        "workspaceRegistryArchive": registry_archive if os.path.isfile(registry_archive) else None,
    }