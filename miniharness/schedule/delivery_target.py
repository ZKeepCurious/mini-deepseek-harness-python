"""Schedule 到期投递的目标解析与会话创建（对齐 runtime.ts resolveTarget）。"""

from __future__ import annotations

import os
import uuid
from typing import Any, Awaitable, Callable

from ..workspace import WorkspaceSessionOwnedError, realpath_normalize
from .workspace_targets import legacy_directory_of

__all__ = ["ScheduleDeliveryError", "delivery_binding_session_id", "resolve_delivery_target"]


class ScheduleDeliveryError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def delivery_binding_session_id(task: dict) -> str:
    target = task.get("target")
    if isinstance(target, dict):
        kind = target.get("kind")
        if kind == "session":
            return target["sessionId"]
        if kind == "new_once":
            return target.get("sessionId") or task["sessionId"]
        if kind == "new":
            pending = task.get("pendingDelivery")
            if isinstance(pending, dict):
                reserved = pending.get("targetSessionId")
                if isinstance(reserved, str) and reserved != "":
                    return reserved
    return task["sessionId"]


def _destination_of(create: dict) -> dict:
    if "destination" in create:
        return create["destination"]
    cwd = create.get("cwd")
    if isinstance(cwd, str) and cwd != "":
        return {"kind": "directory", "cwd": cwd}
    return {"kind": "default"}


def _host_project_cwd(ctx: Any) -> str:
    api = ctx.get("webApi")
    if api is not None and isinstance(getattr(api, "cwd", None), str):
        return api.cwd
    return os.getcwd()


def resolve_create_cwd(ctx: Any, create: dict) -> str:
    destination = _destination_of(create)
    kind = destination.get("kind")
    if kind == "workspace":
        workspace_id = destination.get("workspaceId")
        registry = ctx.get("workspaces")
        workspace = registry.get(workspace_id) if registry is not None else None
        if workspace is None:
            raise ScheduleDeliveryError(
                "workspace/not-found",
                f'workspace "{workspace_id}" not found',
                {"workspaceId": workspace_id},
            )
        return workspace.path
    if kind == "directory":
        return realpath_normalize(destination["cwd"])
    legacy = legacy_directory_of(create)
    if legacy is not None:
        return realpath_normalize(legacy)
    return realpath_normalize(_host_project_cwd(ctx))


def _is_archived(ctx: Any, session_id: str) -> bool:
    registry = ctx.get("workspaces")
    if registry is None:
        return False
    return session_id in registry.archivedSessionIds


async def _reserved_agent(resolve_agent: Callable[[str], Awaitable[Any]], session_id: str) -> Any | None:
    try:
        return await resolve_agent(session_id)
    except (RuntimeError, KeyError):
        return None


async def _bootstrap_agent(ctx: Any, session_id: str, create: dict) -> Any:
    store = ctx.get("sessions")
    agents_svc = ctx.get("agents")
    if store is None or agents_svc is None:
        raise RuntimeError("schedule delivery requires sessions and agents")
    session = store.get(session_id)
    if session is None:
        cwd = resolve_create_cwd(ctx, create)
        os.makedirs(cwd, exist_ok=True)
        meta: dict[str, Any] = {"cwd": cwd}
        preset = create.get("agentPreset")
        if isinstance(preset, str) and preset != "":
            meta["agentPreset"] = preset
        session = store.prepare(session_id, {"meta": meta})
    live = agents_svc.get(session_id)
    if live is not None:
        return live
    templates = agents_svc.list()
    if not templates:
        raise RuntimeError("schedule delivery requires a template agent")
    template = templates[0]
    from ..core.agent_loop.agent import AgentLoop

    loop = AgentLoop(
        session,
        template.adapter,
        template.tools,
        ctx,
        system_prompt=template.system_prompt,
    )
    loop.publish()
    return loop


async def _require_workspace_membership(ctx: Any, session_id: str, workspace: Any) -> None:
    if session_id in workspace.sessionIds:
        return
    try:
        await workspace.attach_session(session_id)
    except WorkspaceSessionOwnedError as error:
        raise ScheduleDeliveryError(
            "session/workspace-attach-failed",
            str(error),
            {"sessionId": session_id, "workspaceId": workspace.id},
        ) from error


async def _optional_directory_attach(ctx: Any, session_id: str, create: dict) -> None:
    registry = ctx.get("workspaces")
    if registry is None:
        return
    cwd = legacy_directory_of(create)
    if cwd is None and "destination" not in create:
        return
    if "destination" in create and create["destination"].get("kind") != "directory":
        return
    directory = cwd if cwd is not None else create.get("destination", {}).get("cwd")
    if not isinstance(directory, str):
        return
    matches = registry.find_by_main_directory(directory)
    if len(matches) != 1:
        return
    try:
        await matches[0].attach_session(session_id)
    except Exception:
        return


async def resolve_delivery_target(
    ctx: Any,
    task: dict,
    *,
    commit: Callable[[dict], Awaitable[None]],
    resolve_agent: Callable[[str], Awaitable[Any]],
) -> tuple[Any, str, dict]:
    """返回 live agent、绑定会话 id、可能因 pending 写入而更新的 task。"""
    target = task.get("target")
    if not isinstance(target, dict):
        session_id = task["sessionId"]
        if _is_archived(ctx, session_id):
            raise ScheduleDeliveryError(
                "schedule/target-archived",
                f"Session {session_id} is archived",
                {"sessionId": session_id},
            )
        agent = await resolve_agent(session_id)
        return agent, session_id, task

    kind = target["kind"]
    create = target.get("create") or {}

    if kind == "session":
        session_id = target["sessionId"]
        if _is_archived(ctx, session_id):
            raise ScheduleDeliveryError(
                "schedule/target-archived",
                f"Session {session_id} is archived",
                {"sessionId": session_id},
            )
        agent = await resolve_agent(session_id)
        return agent, session_id, task

    registry = ctx.get("workspaces")
    workspace = None
    destination = _destination_of(create)
    if destination.get("kind") == "workspace":
        workspace_id = destination.get("workspaceId")
        workspace = registry.get(workspace_id) if registry is not None else None
        if workspace is None:
            raise ScheduleDeliveryError(
                "workspace/not-found",
                f'workspace "{workspace_id}" not found',
                {"workspaceId": workspace_id},
            )

    if kind == "new_once":
        session_id = target.get("sessionId") or task["sessionId"]
    else:
        pending = task.get("pendingDelivery")
        if isinstance(pending, dict) and isinstance(pending.get("targetSessionId"), str):
            session_id = pending["targetSessionId"]
        else:
            session_id = f"session-{uuid.uuid4()}"
            task = {**task, "pendingDelivery": {"targetSessionId": session_id}}
            await commit(task)

    if _is_archived(ctx, session_id):
        raise ScheduleDeliveryError(
            "schedule/target-archived",
            f"Session {session_id} is archived",
            {"sessionId": session_id},
        )

    agent = await _reserved_agent(resolve_agent, session_id)
    if agent is None:
        agent = await _bootstrap_agent(ctx, session_id, create)

    if workspace is not None:
        await _require_workspace_membership(ctx, session_id, workspace)
    else:
        await _optional_directory_attach(ctx, session_id, create)

    return agent, session_id, task