"""MCP probe_server_config（对齐 upstream probe.spec.ts 最小集）。"""
from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
import time
import unittest

from miniharness.core.scope import Context
from miniharness.core.tools import ToolRegistry
from miniharness.mcp.client import apply
from miniharness.mcp.manager import install_mcp_manager
from miniharness.mcp.probe import probe_server_config

_FIXTURE_STDIO = {
    "transport": "stdio",
    "command": sys.executable,
    "args": ["-m", "miniharness.mcp.fixture_server"],
    "serverName": "probe-fixture",
    "reconnect": {"enabled": False},
}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _http_fixture_url() -> tuple[str, subprocess.Popen]:
    import httpx

    port = _free_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "miniharness.mcp.fixture_server",
            "--transport",
            "http",
            "--port",
            str(port),
        ],
    )
    url = f"http://127.0.0.1:{port}/mcp"
    for _ in range(80):
        try:
            httpx.get(url, timeout=0.2)
            return url, proc
        except Exception:
            time.sleep(0.1)
    proc.terminate()
    proc.wait(5)
    raise unittest.SkipTest("fixture http did not start")


def _run(coro):
    return asyncio.run(coro)


class McpProbeTest(unittest.TestCase):
    def _assert_healthy_probe(self, result: dict) -> None:
        self.assertTrue(result["ok"], result)
        self.assertIn("echo", result.get("toolNames") or [])
        self.assertTrue(result["closeConfirmed"], result)
        self.assertNotIn("cleanupError", result)

    def test_probe_stdio_fixture(self):
        result = _run(probe_server_config(Context(), dict(_FIXTURE_STDIO)))
        self._assert_healthy_probe(result)

    def test_probe_http_fixture(self):
        url, proc = _http_fixture_url()
        self.addCleanup(lambda: (proc.terminate(), proc.wait(5)))
        config = {
            "transport": "streamable-http",
            "url": url,
            "serverName": "probe-http",
            "reconnect": {"enabled": False},
        }
        result = _run(probe_server_config(Context(), config))
        self._assert_healthy_probe(result)

    def test_probe_stdio_while_live_connection(self):
        """已装载 stdio 实例时再 probe 同配置（CI 曾卡死的组合，必须有界清理）。"""
        ctx = Context()
        self.addCleanup(ctx.dispose)
        install_mcp_manager(ctx)
        ToolRegistry(ctx)
        conn = _run(apply(ctx, {**_FIXTURE_STDIO, "serverName": _FIXTURE_STDIO["serverName"]}))
        self.addCleanup(conn.dispose)
        outcome = conn.ready.result(timeout=30)
        self.assertIsNone(outcome.get("error"), outcome)
        manager = ctx.get("mcpManager")
        result = manager.probe(_FIXTURE_STDIO["serverName"])
        self._assert_healthy_probe(result)


if __name__ == "__main__":
    unittest.main()