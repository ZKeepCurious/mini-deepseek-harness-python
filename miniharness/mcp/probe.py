"""一次性 MCP server 探测：连接、列工具、关闭，不注册工具、不占 serverName。

对应 dsh：`packages/mcp/mcp-client/src/probe.ts`（probeServer 语义）。
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import Implementation

from ..core.scope import Context
from .bounded_cleanup import finish_generation_close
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
    close_timeout_s = normalized["closeTimeoutMs"] / 1000
    started_at = time.monotonic()
    stage = "connect"
    outcome: dict[str, Any] = {
        "ok": False,
        "stage": stage,
        "message": "probe did not run",
        "durationMs": 0,
        "closeConfirmed": False,
    }

    def remaining_s() -> float:
        return max(0.05, (timeout_ms / 1000) - (time.monotonic() - started_at))

    session: ClientSession | None = None
    cm_stack: list[Any] = []
    http_client: Any = None
    transport_opened = False

    try:
        if normalized["transport"] == "stdio":
            params = create_stdio_parameters(normalized)
            cm = stdio_client(params, pick_errlog())
            read, write = await cm.__aenter__()
            cm_stack.append(cm)
        else:
            params = create_http_parameters(normalized)
            headers = params.get("headers") or {}
            if headers:
                import httpx

                http_client = httpx.AsyncClient(headers=headers, timeout=None)
            cm = streamable_http_client(params["url"], http_client=http_client)
            read, write = await cm.__aenter__()
            cm_stack.append(cm)

        transport_opened = True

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
        close_steps: list[Any] = []
        if session is not None:

            async def _session_exit(s=session):
                await s.__aexit__(None, None, None)

            close_steps.append(_session_exit)
        while cm_stack:
            cm = cm_stack.pop()

            async def _cm_exit(c=cm):
                await c.__aexit__(None, None, None)

            close_steps.append(_cm_exit)
        if http_client is not None and http_client not in cm_stack:

            async def _http_close(client=http_client):
                await client.aclose()

            close_steps.append(_http_close)

        closure = await finish_generation_close(
            close_steps,
            timeout_s=close_timeout_s,
            transport_opened=transport_opened,
        )
        outcome["closeConfirmed"] = closure["closeConfirmed"]
        if closure.get("cleanupError") is not None:
            outcome["cleanupError"] = closure["cleanupError"]
    return outcome