"""域外差集优先触发项：subagents Remote + mcpManager probe/restart。"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from miniharness.core.agent_loop.agent import AgentLoop
from miniharness.core.scope import Context
from miniharness.core.session.persistence import JsonlPersistence
from miniharness.core.session_store import install_sessions
from miniharness.core.tools import ToolRegistry
from miniharness.llm import FakeLlmAdapter
from miniharness.mcp.manager import install_mcp_manager
from miniharness.seams.subagent.continuation import SubagentContinuationManager
from miniharness.web.api import WebApi

_MCP_SERVER_NAME = "outside-triggers-fixture"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _http_fixture_config() -> tuple[dict, subprocess.Popen]:
    """独立 HTTP fixture 进程，避免 probe 与长连接争用同一 stdio 子进程时在
    Py3.10/3.11 + Windows 上 teardown 无限阻塞（CI 实测卡死半小时）。"""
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
            break
        except Exception:
            time.sleep(0.1)
    else:
        proc.terminate()
        proc.wait(5)
        raise unittest.SkipTest("fixture http did not start")
    config = {
        "transport": "streamable-http",
        "url": url,
        "serverName": _MCP_SERVER_NAME,
        "reconnect": {"enabled": False},
    }
    return config, proc


class OutsideApiTriggersTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ctx = Context(name="outside-triggers")
        install_sessions(self.ctx)
        self.persistence = JsonlPersistence(Path(self._tmp.name), compression="none")
        self.ctx.provide("sessionPersistence", self.persistence)
        install_mcp_manager(self.ctx)
        reg = ToolRegistry(self.ctx)
        adapter = FakeLlmAdapter(final_text="ok")
        self.api = WebApi(self.ctx, adapter, tools=reg, cwd=os.getcwd())
        parent_sess = self.api.store.create("parent-a", {"meta": {"cwd": os.getcwd()}})
        self.parent_loop = self.api._attach(parent_sess)
        mgr = SubagentContinuationManager(self.parent_loop, self.persistence)
        self.child_id = mgr.start_continuable(label="子")
        self.parent_id = parent_sess.session_id
        self.addCleanup(self.ctx.dispose)

    def _value(self, response):
        self.assertTrue(response["result"]["ok"], response["result"].get("error"))
        return response["result"]["value"]

    def _error(self, response):
        self.assertFalse(response["result"]["ok"])
        return response["result"]["error"]

    def test_subagents_prompt_returns_message_id(self):
        resp = self.api.dispatch("subagents.prompt", "r1", {
            "requestId": "req-sub-1",
            "childSessionId": self.child_id,
            "delivery": "queue",
            "content": [{"type": "text", "text": "hello sub"}],
        })
        body = self._value(resp)
        self.assertIn("messageId", body)

    def test_subagents_interrupt_accepted(self):
        resp = self.api.dispatch("subagents.interruptByUser", "r2", {
            "childSessionId": self.child_id,
        })
        self.assertEqual(self._value(resp), {"accepted": True})

    def test_subagents_select_model(self):
        resp = self.api.dispatch("subagents.selectModelByUser", "r3", {
            "childSessionId": self.child_id,
            "provider": "fake",
            "model": "fake-model",
        })
        selected = self._value(resp)["selected"]
        self.assertEqual(selected["provider"], "fake")
        self.assertEqual(selected["model"], "fake-model")

    def test_mcp_manager_probe_and_restart(self):
        config, proc = _http_fixture_config()
        self.addCleanup(lambda: (proc.terminate(), proc.wait(5)))
        self.ctx.get("mcpManager").register(_MCP_SERVER_NAME, dict(config), None)
        probe = self._value(
            self.api.dispatch("mcpManager.probe", "r4", {"name": _MCP_SERVER_NAME}))
        self.assertTrue(probe.get("ok") is True, probe)
        self.assertIn("echo", probe.get("toolNames") or [])
        self._value(
            self.api.dispatch("mcpManager.restart", "r5", {"name": _MCP_SERVER_NAME}))


if __name__ == "__main__":
    unittest.main()