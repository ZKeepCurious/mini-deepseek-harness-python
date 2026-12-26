"""Schedule target 写入前规则（对齐 0.4：`invalid_rule` / 工作区存在性）。"""

from __future__ import annotations

from typing import Any

from .domain import ScheduleInputError
from .delivery_target import _destination_of
from .storage import _validate_target

__all__ = ["assert_target_writeable"]


def _assert_create(ctx: Any, create: dict) -> None:
    if "destination" in create and create.get("cwd") is not None:
        raise ScheduleInputError(
            "invalid_rule",
            "schedule target cannot combine destination with cwd",
        )
    destination = _destination_of(create)
    if destination.get("kind") == "workspace":
        workspace_id = destination.get("workspaceId")
        registry = ctx.get("workspaces")
        workspace = registry.get(workspace_id) if registry is not None else None
        if workspace is None:
            raise ScheduleInputError(
                "invalid_rule",
                f'workspace "{workspace_id}" not found',
            )


def assert_target_writeable(ctx: Any, task_id: str, target: dict) -> dict:
    """校验并规范化 target；未知工作区或 destination+cwd 互斥报 ``invalid_rule``。"""
    normalized = _validate_target(task_id, target)
    kind = normalized["kind"]
    if kind in ("new", "new_once"):
        _assert_create(ctx, normalized.get("create") or {})
    return normalized