"""`agentTeam` 会话投影（对齐上游 agent-team/src/projection.ts 客户端子集）。

只折叠 `team/mode` 与 `team/task`；成员与邮箱由 `subagentCatalog` 等其它面承载。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ...session_projection import ProjectionDefinition
from .task_board import scopes_overlap
from .task_graph import assert_task_graph_candidate, TeamTaskGraphError
from .types import TeamTaskSnapshot, is_numeric_task_id

__all__ = [
    "AGENT_TEAM_PROJECTION_KEY",
    "AGENT_TEAM_STATE_VERSION",
    "TeamProjectionState",
    "register_agent_team_projection",
    "agent_team_projection_definition",
    "team_projection_wire_view",
    "apply_agent_team_projection",
]

AGENT_TEAM_PROJECTION_KEY = "agentTeam"
AGENT_TEAM_STATE_VERSION = 7


@dataclass
class TeamProjectionState:
    inherited_event_count: int = 0
    enabled: bool | None = None
    id: str = ""
    tasks: list[TeamTaskSnapshot] = field(default_factory=list)
    next_task_number: int = 1
    failure: str | None = None


def _empty_state(header: dict, inherited: int) -> TeamProjectionState:
    session_id = header.get("id") if isinstance(header, dict) else None
    if not isinstance(session_id, str) or session_id == "":
        session_id = ""
    return TeamProjectionState(
        inherited_event_count=inherited,
        id=session_id,
        tasks=[],
        next_task_number=1,
    )


def _task_snapshot_from(data: dict) -> TeamTaskSnapshot:
    task = data.get("task")
    if not isinstance(task, dict):
        raise ValueError("persisted Agent Teams team/task payload is invalid")
    return TeamTaskSnapshot.from_dict(task)


def _replace_task(tasks: list[TeamTaskSnapshot], task: TeamTaskSnapshot) -> list[TeamTaskSnapshot]:
    index = next((i for i, row in enumerate(tasks) if row.id == task.id), -1)
    if index < 0:
        return [*tasks, task]
    out = list(tasks)
    out[index] = task
    return out


def _apply_task(state: TeamProjectionState, task: TeamTaskSnapshot) -> TeamProjectionState:
    prior = next((row for row in state.tasks if row.id == task.id), None)
    if prior is None and task.revision != 1:
        raise ValueError(f'team task "{task.id}" must begin at revision 1')
    if prior is not None and task.revision != prior.revision + 1:
        raise ValueError(f'team task "{task.id}" revision is not contiguous')
    live = [row for row in state.tasks if row.status != "deleted"]
    try:
        assert_task_graph_candidate(live, task)
    except TeamTaskGraphError as error:
        raise ValueError(str(error)) from error
    next_number = state.next_task_number
    if is_numeric_task_id(task.id):
        suffix = int(task.id.split("-", 1)[1])
        next_number = max(next_number, suffix + 1 if suffix < 2**53 - 1 else suffix)
    enabled = state.enabled if state.enabled is not None else True
    return TeamProjectionState(
        inherited_event_count=state.inherited_event_count,
        enabled=enabled,
        id=state.id,
        tasks=_replace_task(state.tasks, task),
        next_task_number=next_number,
        failure=state.failure,
    )


def _mapping_data(value: Any) -> dict | None:
    if isinstance(value, dict):
        return value
    if getattr(value, "get", None) is not None:
        enabled = value.get("enabled")
        return {"enabled": enabled}
    return None


def apply_agent_team_projection(state: TeamProjectionState, event: dict) -> TeamProjectionState:
    if state.failure is not None and event.get("type") != "team/mode":
        return state
    try:
        etype = event.get("type")
        if etype == "team/mode":
            seq = event.get("seq", 0)
            if isinstance(seq, int) and seq < state.inherited_event_count:
                return state
            data = _mapping_data(event.get("data"))
            if data is None or not isinstance(data.get("enabled"), bool):
                raise ValueError("persisted Agent Teams team/mode payload is invalid")
            return TeamProjectionState(
                inherited_event_count=state.inherited_event_count,
                enabled=data["enabled"],
                id=state.id,
                tasks=state.tasks,
                next_task_number=state.next_task_number,
                failure=state.failure,
            )
        if etype != "team/task":
            return state
        data = event.get("data")
        if not isinstance(data, dict) and getattr(data, "get", None) is None:
            raise ValueError("persisted Agent Teams team/task payload is invalid")
        if not isinstance(data, dict):
            data = {
                "version": data.get("version"),
                "teamId": data.get("teamId"),
                "task": data.get("task"),
            }
        version = data.get("version")
        team_id = data.get("teamId")
        if version != 2 or team_id != state.id:
            return state
        return _apply_task(state, _task_snapshot_from(data))
    except ValueError as error:
        message = str(error)
        return TeamProjectionState(
            inherited_event_count=state.inherited_event_count,
            enabled=state.enabled,
            id=state.id,
            tasks=state.tasks,
            next_task_number=state.next_task_number,
            failure=state.failure or message,
        )


def _task_ready(state: TeamProjectionState, task: TeamTaskSnapshot) -> bool:
    by_id = {row.id: row for row in state.tasks}
    return all(
        by_id.get(blocker) is not None and by_id[blocker].status == "completed"
        for blocker in task.blockedBy
    )


def _task_wire_view(state: TeamProjectionState, task: TeamTaskSnapshot) -> dict[str, Any]:
    warnings: list[str] = []
    if task.status in ("pending", "in_progress"):
        for other in state.tasks:
            if other.id == task.id or other.status != "in_progress":
                continue
            if any(
                scopes_overlap(left, right)
                for left in task.writeScopes
                for right in other.writeScopes
            ):
                warnings.append(f"write scopes overlap with {other.id}")
    out: dict[str, Any] = {
        "id": task.id,
        "revision": task.revision,
        "subject": task.subject,
        "description": task.description,
        "status": task.status,
        "blockedBy": list(task.blockedBy),
        "writeScopes": list(task.writeScopes),
        "ready": task.status == "pending" and _task_ready(state, task),
        "writeScopeWarnings": warnings,
    }
    if task.ownerId is not None:
        out["ownerId"] = task.ownerId
    return out


def team_projection_wire_view(state: TeamProjectionState) -> dict[str, Any]:
    enabled = state.enabled is True
    tasks = [
        _task_wire_view(state, task)
        for task in state.tasks
        if task.status != "deleted"
    ]
    out: dict[str, Any] = {"enabled": enabled, "tasks": tasks}
    if state.failure is not None:
        out["failure"] = state.failure
    return out


def agent_team_projection_definition() -> ProjectionDefinition:
    return ProjectionDefinition(
        key=AGENT_TEAM_PROJECTION_KEY,
        init=lambda header, inherited: _empty_state(header, inherited),
        apply=apply_agent_team_projection,
        state_version=AGENT_TEAM_STATE_VERSION,
        view=team_projection_wire_view,
    )


def register_agent_team_projection(registry) -> object | None:
    try:
        return registry.register(agent_team_projection_definition())
    except ValueError as error:
        if "already registered" in str(error) and f"stateVersion {AGENT_TEAM_STATE_VERSION}" in str(error):
            return None
        raise


def projection_enabled_from_events(events: list[dict], session_id: str) -> bool:
    """从已提交事件折出 team mode（无注册表时的 host 辅助读）。"""
    state = _empty_state({"id": session_id}, 0)
    for event in events:
        state = apply_agent_team_projection(state, event)
    return state.enabled is True