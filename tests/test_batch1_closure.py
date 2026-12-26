"""040 第一批准出：可自动化门禁（B3/B4/D3 子集）。"""
from __future__ import annotations

import os
import tempfile
import threading
import unittest

from miniharness.core.agents import install_agents
from miniharness.core.scope import Context
from miniharness.core.session_store import install_sessions
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi
from miniharness.web.launcher import uvicorn_options


class Batch1RouteHygieneTest(unittest.TestCase):
    def test_session_page_not_exposed(self):
        routes = set(WebApi.ROUTES)
        self.assertNotIn("session/page", routes)
        self.assertIn("session/events", routes)


class Batch1ConcurrentSessionTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="batch1-concurrent")
        self.addCleanup(self.ctx.dispose)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        install_agents(self.ctx)
        install_sessions(self.ctx)
        self.api = WebApi(self.ctx, FakeLlmAdapter())
        self.cwd = os.path.join(self.tmp.name, "work")
        os.makedirs(self.cwd, exist_ok=True)

    def _value(self, response):
        self.assertTrue(response["result"]["ok"], response["result"].get("error"))
        return response["result"]["value"]

    def test_concurrent_session_create_unique_ids(self):
        results: list[dict] = [None] * 12

        def worker(index: int) -> None:
            results[index] = self.api.dispatch(
                "session/create", f"c{index}", {"cwd": self.cwd})

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5.0)
            self.assertFalse(thread.is_alive())
        ids = []
        for response in results:
            self.assertIsNotNone(response)
            ids.append(self._value(response)["sessionId"])
        self.assertEqual(len(set(ids)), 12)

    def test_events_page_live_session(self):
        session_id = self._value(self.api.dispatch(
            "session/create", "r0", {"cwd": self.cwd}))["sessionId"]
        page = self._value(self.api.dispatch("session/events", "e0", {
            "address": {"kind": "session", "sessionId": session_id},
            "maxMessages": 50,
        }))
        self.assertIn("records", page)
        self.assertIn("hasMore", page)


class Batch1WsTransportTest(unittest.TestCase):
    def test_uvicorn_deflate_default_enabled(self):
        token = os.environ.pop("MINIHARNESS_WS_PER_MESSAGE_DEFLATE", None)
        try:
            opts = uvicorn_options()
            self.assertIs(opts.get("ws_per_message_deflate"), True)
        finally:
            if token is not None:
                os.environ["MINIHARNESS_WS_PER_MESSAGE_DEFLATE"] = token

    def test_uvicorn_deflate_can_disable(self):
        os.environ["MINIHARNESS_WS_PER_MESSAGE_DEFLATE"] = "false"
        try:
            opts = uvicorn_options()
            self.assertIs(opts["ws_per_message_deflate"], False)
        finally:
            os.environ.pop("MINIHARNESS_WS_PER_MESSAGE_DEFLATE", None)


if __name__ == "__main__":
    unittest.main()