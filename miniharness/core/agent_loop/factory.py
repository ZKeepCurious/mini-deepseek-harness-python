"""Agent-loop 工厂：向 ctx.agents 登记 `AgentFactory.start`。

上游对照：`packages/core/agent-loop/src/index.ts` `AgentLoop` 的
`setFactory` + `startAgent`。三态请求 `create` / `data` / `resume` 都走
同一构造 → `publish`。调用方（Web / schedule / CLI）不再直接 `AgentLoop(...)`。
Web 层在事件循环内再 `start_driver`。
"""
from __future__ import annotations

from typing import Any

from .agent import AgentLoop

__all__ = ["AgentLoopFactory", "install_agent_loop_factory"]


class AgentLoopFactory:
    """`factory.start(owner_ctx, request) → {agent, dispose}`。"""

    def __init__(self, ctx, adapter, tools, **loop_options):
        self.ctx = ctx
        self.adapter = adapter
        self.tools = tools
        self.loop_options = loop_options

    def start(self, owner_ctx, request: dict) -> dict:
        kind = request.get("kind")
        parent = owner_ctx if owner_ctx is not None else self.ctx
        sessions = parent.get("sessions") or self.ctx.get("sessions")
        if sessions is None:
            raise RuntimeError("agent factory requires the sessions service")
        if kind == "create":
            meta = dict(request["meta"]) if request.get("meta") else {}
            session = sessions.prepare(request["sessionId"], {"meta": meta})
            source = "startup"
        elif kind == "resume":
            session = sessions.get(request["sessionId"])
            if session is None:
                raise RuntimeError(
                    f'cannot resume: session "{request["sessionId"]}" is not in the store')
            source = "resume"
        elif kind == "data":
            session = request["data"]
            if getattr(session, "session_id", None) is None:
                raise RuntimeError("agent factory data request requires a Session")
            source = "startup"
        else:
            raise RuntimeError(f'unknown AgentStartRequest kind "{kind}"')
        loop = AgentLoop(
            session, self.adapter, self.tools, parent, **self.loop_options)
        loop.publish(source)
        return {"agent": loop, "dispose": loop.dispose}


def install_agent_loop_factory(ctx, adapter, tools, **loop_options) -> AgentLoopFactory:
    """登记唯一工厂（幂等：已是本适配器的工厂则复用）。"""
    from ..agents import install_agents

    agents = install_agents(ctx)
    existing = getattr(agents, "_factory", None)
    if existing is not None:
        if (isinstance(existing, AgentLoopFactory)
                and existing.adapter is adapter
                and existing.tools is tools):
            return existing
        raise RuntimeError("an agent factory is already registered")
    factory = AgentLoopFactory(ctx, adapter, tools, **loop_options)
    agents.set_factory(factory)
    return factory
