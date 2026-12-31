"""Agent 工具：`tool-cordis` 族 → `pluginRuntime` / `cordisInspect`（SPR 模型路径）。"""
from __future__ import annotations

import json
from typing import Any

from ..core.tools import Tool
from .cordis_inspect import CordisInspectError, CordisInspectService
from .plugin_runtime import PluginRuntimeFault

__all__ = ["install_tool_cordis"]

_CORDIS_INSPECT_DESCRIPTION = (
    "Inspect runtime APIs before writing or configuring plugins. Omit query to discover "
    "providers, methods, and input schemas; then query an exact entry from that directory. "
    "Read-only: cannot invoke business Service methods or modify the runtime. "
    "Client queries require a connected page."
)

_JSON_RENDER = lambda _args, value: json.dumps(value, indent=2, ensure_ascii=False)


def _require_agent(exec_: Any) -> Any:
    agent = getattr(exec_, "agent", None)
    if agent is None:
        raise CordisInspectError(
            "Cordis inspection requires an Agent-backed session",
            "TOOL_CONTEXT_UNAVAILABLE",
        )
    return agent


def _require_runtime(ctx: Any) -> Any:
    runtime = ctx.get("pluginRuntime")
    if runtime is None:
        raise RuntimeError("pluginRuntime is not installed")
    return runtime


def _session_id(agent: Any) -> str:
    session_id = getattr(getattr(agent, "session", None), "session_id", None)
    if not isinstance(session_id, str) or session_id == "":
        raise CordisInspectError(
            "Cordis tools require an Agent-backed session",
            "TOOL_CONTEXT_UNAVAILABLE",
        )
    return session_id


def _spr_fault(error: PluginRuntimeFault) -> dict[str, Any]:
    return {"ok": False, "code": error.code, "message": str(error)}


def register_tool_cordis(agent: Any) -> Any:
    reg = getattr(agent, "tools", None)
    if reg is None:
        raise RuntimeError("tool-cordis requires agent.tools")
    ctx = agent.ctx
    inspect: CordisInspectService = ctx.get("cordisInspect")
    if inspect is None:
        raise RuntimeError("tool-cordis requires ctx.cordisInspect")

    def cordis_inspect_execute(args: dict, exec_: Any) -> Any:
        agent_ = _require_agent(exec_)
        query = args.get("query")
        if query is None:
            return {"providers": inspect.list()}
        if not isinstance(query, dict):
            raise CordisInspectError("query must be an object", "INSPECT_INVALID_INPUT")
        platform = query.get("platform")
        provider = query.get("provider")
        method = query.get("method")
        if not isinstance(platform, str) or not isinstance(provider, str) or not isinstance(method, str):
            raise CordisInspectError(
                "query requires platform, provider, and method strings",
                "INSPECT_INVALID_INPUT",
            )
        input_value = query.get("input")
        data = inspect.query(
            platform, provider, method, input_value, agent_, getattr(exec_, "signal", None))
        return {
            "platform": platform,
            "provider": provider,
            "method": method,
            "data": data,
        }

    def cordis_inspect_list_execute(_args: dict, exec_: Any) -> Any:
        _require_agent(exec_)
        return {"providers": inspect.list()}

    def cordis_inspect_query_execute(args: dict, exec_: Any) -> Any:
        return cordis_inspect_execute({"query": args.get("query")}, exec_)

    def cordis_inspect_self_execute(_args: dict, exec_: Any) -> Any:
        agent_ = _require_agent(exec_)
        runtime = _require_runtime(ctx)
        session_id = _session_id(agent_)
        rows = runtime.inventory(session_id)
        return {"inventory": rows, "providers": inspect.list()}

    def cordis_define_execute(args: dict, exec_: Any) -> Any:
        runtime = _require_runtime(ctx)
        session_id = _session_id(_require_agent(exec_))
        module = args.get("module")
        if not isinstance(module, str) or module.strip() == "":
            return {"ok": False, "code": "invalid-args", "message": "module is required (python import path)"}
        try:
            return runtime.define({
                "sessionId": session_id,
                "name": args.get("name"),
                "purpose": args.get("purpose"),
                "module": module.strip(),
                "provides": args.get("provides"),
            })
        except PluginRuntimeFault as error:
            return _spr_fault(error)

    def cordis_run_execute(args: dict, exec_: Any) -> Any:
        runtime = _require_runtime(ctx)
        session_id = _session_id(_require_agent(exec_))
        plugin_id = args.get("pluginId")
        if not isinstance(plugin_id, str) or plugin_id == "":
            return {"ok": False, "code": "invalid-args", "message": "pluginId is required"}
        try:
            payload: dict[str, Any] = {
                "sessionId": session_id,
                "pluginId": plugin_id,
                "mode": args.get("mode") if isinstance(args.get("mode"), str) else "run",
            }
            package_id = args.get("packageId")
            if isinstance(package_id, str) and package_id != "":
                payload["packageId"] = package_id
            return runtime.activate(payload)
        except PluginRuntimeFault as error:
            return _spr_fault(error)

    def cordis_stop_execute(args: dict, exec_: Any) -> Any:
        runtime = _require_runtime(ctx)
        _require_agent(exec_)
        run_id = args.get("runId")
        if not isinstance(run_id, str) or run_id == "":
            plugin_id = args.get("pluginId")
            if isinstance(plugin_id, str) and plugin_id != "":
                try:
                    status = runtime.status({"pluginId": plugin_id})
                except PluginRuntimeFault as error:
                    return _spr_fault(error)
                run_id = status.get("runId")
            if not isinstance(run_id, str) or run_id == "":
                return {"ok": False, "code": "invalid-args", "message": "runId or running pluginId is required"}
        try:
            return runtime.deactivate({"runId": run_id})
        except PluginRuntimeFault as error:
            return _spr_fault(error)

    def cordis_undefine_execute(args: dict, exec_: Any) -> Any:
        runtime = _require_runtime(ctx)
        _require_agent(exec_)
        plugin_id = args.get("pluginId")
        if not isinstance(plugin_id, str) or plugin_id == "":
            return {"ok": False, "code": "invalid-args", "message": "pluginId is required"}
        try:
            return runtime.undefine({"pluginId": plugin_id})
        except PluginRuntimeFault as error:
            return _spr_fault(error)

    def _inspect_tool(name: str, description: str, execute: Any, query_schema: bool) -> Tool:
        properties = {
            "query": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "platform": {"type": "string", "enum": ["host", "client"]},
                    "provider": {"type": "string"},
                    "method": {"type": "string"},
                    "input": {"type": "object"},
                },
                "required": ["platform", "provider", "method"] if query_schema else [],
            },
        }
        return Tool(
            name=name,
            description=description,
            parameters={"type": "object", "properties": properties, "additionalProperties": False},
            output={"schema": {"type": "object"}},
            execute=execute,
            render=_JSON_RENDER,
            is_concurrency_safe=True,
        )

    tools = [
        _inspect_tool("cordis_inspect", _CORDIS_INSPECT_DESCRIPTION, cordis_inspect_execute, False),
        Tool(
            name="cordis_inspect_list",
            description="List Cordis inspect providers (legacy alias of cordis_inspect directory).",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            output={"schema": {"type": "object"}},
            execute=cordis_inspect_list_execute,
            render=_JSON_RENDER,
            is_concurrency_safe=True,
        ),
        Tool(
            name="cordis_inspect_query",
            description="Query one Cordis inspect provider method (legacy alias).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "object"},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            output={"schema": {"type": "object"}},
            execute=cordis_inspect_query_execute,
            render=_JSON_RENDER,
            is_concurrency_safe=True,
        ),
        Tool(
            name="cordis_inspect_self",
            description="SPR inventory snapshot plus inspect provider directory.",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            output={"schema": {"type": "object"}},
            execute=cordis_inspect_self_execute,
            render=_JSON_RENDER,
            is_concurrency_safe=True,
        ),
        Tool(
            name="cordis_define",
            description="Define a session-scoped dynamic plugin via SPR (python module apply).",
            parameters={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "purpose": {"type": "string"},
                    "module": {"type": "string", "description": "Python import path with apply(ctx)."},
                    "provides": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "purpose", "module"],
            },
            output={"schema": {"type": "object"}},
            execute=cordis_define_execute,
            render=_JSON_RENDER,
            is_concurrency_safe=False,
        ),
        Tool(
            name="cordis_run",
            description="Activate (run host half) of an installed or dynamic plugin via SPR.",
            parameters={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "pluginId": {"type": "string"},
                    "packageId": {"type": "string"},
                    "mode": {"type": "string", "enum": ["run", "replace"]},
                },
                "required": ["pluginId"],
            },
            output={"schema": {"type": "object"}},
            execute=cordis_run_execute,
            render=_JSON_RENDER,
            is_concurrency_safe=False,
        ),
        Tool(
            name="cordis_stop",
            description="Deactivate an active plugin run via SPR.",
            parameters={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "runId": {"type": "string"},
                    "pluginId": {"type": "string"},
                },
            },
            output={"schema": {"type": "object"}},
            execute=cordis_stop_execute,
            render=_JSON_RENDER,
            is_concurrency_safe=False,
        ),
        Tool(
            name="cordis_undefine",
            description="Undefine a dynamic plugin via SPR.",
            parameters={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "pluginId": {"type": "string"},
                },
                "required": ["pluginId"],
            },
            output={"schema": {"type": "object"}},
            execute=cordis_undefine_execute,
            render=_JSON_RENDER,
            is_concurrency_safe=False,
        ),
    ]

    disposers = [reg.register(tool, scope=agent.ctx) for tool in tools]

    def disposer() -> None:
        for dispose in reversed(disposers):
            dispose()

    return disposer


def install_tool_cordis(ctx: Any) -> Any:
    """订阅 agent/created，为每个 agent 注册 cordis 工具集。"""
    attached: set[int] = set()

    def attach(agent: Any) -> None:
        key = id(agent)
        if key in attached:
            return
        agent.ctx.effect(lambda: register_tool_cordis(agent), "tool-cordis")
        attached.add(key)

    def on_agent_created(payload: Any) -> None:
        if isinstance(payload, dict):
            agent = payload.get("agent")
            if agent is not None:
                attach(agent)

    dispose_listener = ctx.on("agent/created", on_agent_created)
    agents = ctx.get("agents")
    if agents is not None:
        for agent in agents.roots():
            attach(agent)

    def disposer() -> None:
        dispose_listener()
        attached.clear()

    return disposer