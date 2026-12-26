"""040 pilot §3–§5 可自动化切片（非浏览器真登录）。

手证清单：status/mini-harness/040-pilot-hand-evidence.md
"""
from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path

from miniharness.core.scope import Context
from miniharness.core.session.persistence import JsonlPersistence
from miniharness.core.session_store import install_sessions
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi

CWD = os.getcwd()


def _run(coro):
    return asyncio.run(coro)


def _value(response):
    assert response["result"]["ok"], response["result"].get("error")
    return response["result"]["value"]


class PilotD1UsableProviderTest(unittest.TestCase):
    """scope: onboarding-usable-provider — 无会话可先拉目录再建会话并发首轮。"""

    def test_catalog_before_session_then_first_turn(self):
        ctx = Context(name="pilot-usable-provider")
        self.addCleanup(ctx.dispose)
        api = WebApi(ctx, FakeLlmAdapter())

        catalog = _value(api.dispatch("models.catalog", "rid-catalog", {}))
        self.assertIn("fake", catalog["routableProviders"])
        self.assertEqual(catalog["failures"], [])
        self.assertEqual(len(api.store.list()), 0)

        session_id = _value(api.dispatch(
            "session.create", "rid-create", {"cwd": CWD}))["sessionId"]
        _value(api.dispatch("session.selectModel", "rid-model", {
            "sessionId": session_id,
            "provider": "fake",
            "model": "fake-model",
        }))

        async def first_turn():
            _value(api.dispatch("session.prompt", "rid-prompt", {
                "sessionId": session_id,
                "mode": "queue",
                "requestId": "pilot-req-1",
                "content": [{"type": "text", "text": "pilot first turn"}],
            }))
            await api._agents[session_id].when_idle_async()

        _run(first_turn())
        types = [ev["type"] for ev in api.store.get(session_id).events]
        self.assertIn("assistant/message", types)


class PilotB3ColdListTest(unittest.TestCase):
    """pilot §4：冷会话在重启式新 WebApi 上仍出现在 sidebar 列表。"""

    def test_jsonl_session_visible_after_new_api_instance(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        pers = JsonlPersistence(root, compression="none")
        session_id = "session-pilot-cold"
        pers.declare(
            session_id,
            {"cwd": CWD, "isSeeded": False, "delegationDepth": 0},
            created_at=9000,
            cwd=CWD,
        )
        pers.append(session_id, {"type": "turn/start", "seq": 0, "time": 9000,
                                  "data": {"turn": 1}})
        pers.append(
            session_id,
            {
                "type": "user/message",
                "seq": 1,
                "time": 9001,
                "data": {
                    "message": {
                        "id": "m-pilot",
                        "role": "user",
                        "content": [{"type": "text", "text": "after restart"}],
                        "source": {"kind": "user"},
                    },
                    "turn": {"start": {"kind": "user"}},
                },
                "surfaceOp": "append",
            },
        )
        pers.flush()

        ctx = Context(name="pilot-cold-a")
        self.addCleanup(ctx.dispose)
        install_sessions(ctx)
        ctx.provide("sessionPersistence", pers)
        api_a = WebApi(ctx, FakeLlmAdapter())
        items_a = _value(api_a.dispatch("session.list", "l0", {}))["items"]
        self.assertEqual(next(i for i in items_a if i["sessionId"] == session_id)["cwd"], CWD)

        ctx.dispose()

        ctx_b = Context(name="pilot-cold-b")
        self.addCleanup(ctx_b.dispose)
        install_sessions(ctx_b)
        ctx_b.provide("sessionPersistence", pers)
        api_b = WebApi(ctx_b, FakeLlmAdapter())
        items_b = _value(api_b.dispatch("session.list", "l1", {}))["items"]
        row = next(i for i in items_b if i["sessionId"] == session_id)
        self.assertIs(row["agentAvailable"], False)
        self.assertEqual(row["updatedAt"], 9001)


if __name__ == "__main__":
    unittest.main()