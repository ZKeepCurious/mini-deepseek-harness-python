"""MCP 管理面：已装载 server 的 probe / restart（对齐 mcp-manager Remote 面）。"""
from __future__ import annotations

import asyncio
import threading
from typing import Any

from ..core.scope import Context, Service

__all__ = ["McpServerManager", "install_mcp_manager"]


class McpServerManager(Service):
    """按 serverName 跟踪 mcp-client 实例与原始配置。"""

    def __init__(self, ctx: Context):
        super().__init__(ctx, "mcpManager")
        self._lock = threading.Lock()
        self._entries: dict[str, dict[str, Any]] = {}

    def register(self, name: str, config: dict, connection: Any) -> None:
        with self._lock:
            self._entries[name] = {"config": dict(config), "connection": connection}

    def unregister(self, name: str) -> None:
        with self._lock:
            self._entries.pop(name, None)

    def _entry(self, name: str) -> dict[str, Any]:
        with self._lock:
            entry = self._entries.get(name)
        if entry is None:
            raise KeyError(
                f'mcp-manager: unknown server "{name}" — it is neither configured nor registered')
        return entry

    def probe(self, name: str) -> dict:
        from .probe import probe_server_config

        entry = self._entry(name)
        return asyncio.run(probe_server_config(self.ctx, entry["config"]))

    def restart(self, name: str) -> None:
        from .client import _release_server_name, apply

        entry = self._entry(name)
        config = entry["config"]
        connection = entry.get("connection")
        if connection is not None:
            connection.dispose()
        _release_server_name(self.ctx, name)
        new_conn = asyncio.run(apply(self.ctx, dict(config)))
        entry["config"] = dict(config)
        entry["connection"] = new_conn


def install_mcp_manager(ctx: Context) -> McpServerManager:
    existing = ctx.get("mcpManager")
    if existing is not None:
        return existing
    manager = McpServerManager(ctx)
    return manager