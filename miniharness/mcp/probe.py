"""一次性 MCP server 探测：连接、列工具、关闭，不注册工具、不占 serverName。

对应 dsh：`packages/mcp/mcp-client/src/probe.ts`（probeServer 语义）。
"""
from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import Implementation

from ..core.scope import Context
from .transport import create_http_parameters, create_stdio_parameters, pick_errlog
from .types import resolve_mcp_config

_DEFAULT_TIMEOUT_MS = 30_000
_PROBE_MAX_TOOL_NAMES = 512
_RPC_TIMEOUT_S = 5.0
_CONNECT_OPEN_TIMEOUT_S = 30.0

__all__ = ["probe_server_config"]


async def _run_rpc(coro, timeout_s: float):
    return await asyncio.wait_for(coro, timeout=timeout_s)


async def probe_server_config(_ctx: Context, config: dict,
                              *, timeout_ms: int = _DEFAULT_TIMEOUT_MS) -> dict:
    """探测一个 server 配置，返回 `McpProbeResult` 形状（含 closeConfirmed）。"""
    normalized = resolve_mcp_config(config)
    started_at = time.monotonic()
    stage = "connect"
    close_confirmed = False
    cleanup_error: str | None = None
    outcome: dict[str, Any]

    def remaining_s() -> float:
        return max(0.05, (timeout_ms / 1000) - (time.monotonic() - started_at))

    session: ClientSession | None = None
    cm_stack: list[Any] = []

    async def _close_cm(coro_factory, timeout_s: float) -> None:
        nonlocal cleanup_error
        task = asyncio.create_task(coro_factory())
        try:
            await asyncio.wait_for(task, timeout=timeout_s)
        except BaseException as error:  # noqa: BLE001 - teardown 只记 cleanupError，不冒泡
            cleanup_error = cleanup_error or str(error)
            if not task.done():
                task.cancel()
            with contextlib.suppress(BaseException):
                await task

    async def _close_all() -> None:
        nonlocal close_confirmed, cleanup_error, session
        if session is not None:
            await _close_cm(
                lambda: session.__aexit__(None, None, None), 5.0)
            session = None
        while cm_stack:
            cm = cm_stack.pop()
            await _close_cm(lambda cm=cm: cm.__aexit__(None, None, None), 5.0)
        close_confirmed = cleanup_error is None

    try:
        if normalized["transport"] == "stdio":
            params = create_stdio_parameters(normalized)
            cm = stdio_client(params, pick_errlog())
            read, write = await cm.__aenter__()
            cm_stack.append(cm)
        else:
            params = create_http_parameters(normalized)
            headers = params.get("headers") or {}
            http_client = None
            if headers:
                import httpx

                http_client = httpx.AsyncClient(headers=headers, timeout=None)
            cm = streamable_http_client(params["url"], http_client=http_client)
            read, write = await cm.__aenter__()
            cm_stack.append(cm)
            if http_client is not None:
                cm_stack.append(http_client)

        session = ClientSession(
            read, write,
            client_info=Implementation(name="dsh-mcp-probe", version="0.0.1"),
        )
        await session.__aenter__()
        init = await _run_rpc(session.initialize(), min(_CONNECT_OPEN_TIMEOUT_S, remaining_s()))
        server_info = None
        identity = init.server_info
        if identity is not None:
            server_info = {"name": identity.name, "version": identity.version}
        stage = "list"
        tool_names: list[str] = []
        truncated = False
        result = await _run_rpc(session.list_tools(), min(_RPC_TIMEOUT_S, remaining_s()))
        for tool in result.tools:
            if len(tool_names) >= _PROBE_MAX_TOOL_NAMES:
                truncated = True
                break
            tool_names.append(tool.name)
        duration_ms = int((time.monotonic() - started_at) * 1000)
        outcome = {
            "ok": True,
            "toolNames": tool_names,
            "truncated": truncated,
            "durationMs": duration_ms,
            "closeConfirmed": False,
        }
        if server_info is not None:
            outcome["serverInfo"] = server_info
    except Exception as error:  # noqa: BLE001
        duration_ms = int((time.monotonic() - started_at) * 1000)
        outcome = {
            "ok": False,
            "stage": stage,
            "message": str(error),
            "durationMs": duration_ms,
            "closeConfirmed": False,
        }
    finally:
        await _close_all()
        outcome["closeConfirmed"] = close_confirmed
        if cleanup_error is not None:
            outcome["cleanupError"] = cleanup_error
    return outcome