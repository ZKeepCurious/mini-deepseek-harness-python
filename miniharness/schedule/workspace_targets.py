"""启动时将 `create.cwd` 认领为 `destination.workspace`（对齐 workspace-targets.ts）。"""

from __future__ import annotations

from typing import Any

from .storage import schedule_task_schema

__all__ = ["adopt_workspace_targets", "legacy_directory_of"]


def legacy_directory_of(create: dict[str, Any]) -> str | None:
    if "destination" in create:
        return None
    cwd = create.get("cwd")
    if isinstance(cwd, str) and cwd != "":
        return cwd
    return None


def _warn(logger: Any, message: str) -> None:
    if logger is not None and hasattr(logger, "warn"):
        logger.warn(message)


async def adopt_workspace_targets(
    ctx: Any,
    domain: Any,
    *,
    logger: Any = None,
) -> bool:
    registry = ctx.get("workspaces")
    if registry is None:
        return False
    tasks = domain.table("tasks")
    changed = False
    for task_id, task in list(tasks.entries()):
        target = task.get("target")
        if not isinstance(target, dict):
            continue
        if target.get("kind") == "session":
            continue
        create = target.get("create")
        if not isinstance(create, dict):
            continue
        directory = legacy_directory_of(create)
        if directory is None:
            continue
        try:
            matches = registry.find_by_main_directory(directory)
        except Exception as error:  # noqa: BLE001 - durable boundary logs
            _warn(
                logger,
                f"schedule: task {task_id} keeps directory {directory!r}: {error}",
            )
            continue
        if len(matches) != 1:
            continue
        workspace = matches[0]
        adopted_create: dict[str, Any] = {
            "destination": {"kind": "workspace", "workspaceId": workspace.id},
        }
        preset = create.get("agentPreset")
        if isinstance(preset, str) and preset != "":
            adopted_create["agentPreset"] = preset
        if target.get("kind") == "new":
            new_target = {"kind": "new", "create": adopted_create}
        else:
            session_id = target.get("sessionId", task.get("sessionId"))
            new_target = {
                "kind": "new_once",
                "sessionId": session_id,
                "create": adopted_create,
            }
        candidate = {**task, "target": new_target}
        parsed = schedule_task_schema["~standard"].validate(candidate)
        if "issues" in parsed:
            _warn(
                logger,
                f"schedule: task {task_id} could not adopt workspace target: {parsed['issues']}",
            )
            continue
        await tasks.put(task_id, parsed["value"])
        changed = True
    return changed