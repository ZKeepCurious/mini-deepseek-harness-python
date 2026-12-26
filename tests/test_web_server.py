"""web/server.py 载体冒烟：unary + Bearer + mux 流。"""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

from fastapi.testclient import TestClient

from miniharness.core.scope import Context
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi
from miniharness.web.envelope import client_request
from miniharness.web.server import create_app


class WebServerSmokeTest(unittest.TestCase):
    def setUp(self):
        self._prev = os.environ.get("MINIHARNESS_WEB_TOKEN")
        os.environ["MINIHARNESS_WEB_TOKEN"] = "test-token"
        self.ctx = Context(name="web-server-smoke")
        self.addCleanup(self.ctx.dispose)
        self.addCleanup(self._restore_token)
        self.api = WebApi(self.ctx, FakeLlmAdapter())
        self.client = TestClient(create_app(self.api))

    def _restore_token(self):
        if self._prev is None:
            os.environ.pop("MINIHARNESS_WEB_TOKEN", None)
        else:
            os.environ["MINIHARNESS_WEB_TOKEN"] = self._prev

    def test_unary_session_list_without_bearer_rejected(self):
        body = client_request("r1", "session/list", {"args": {}})
        response = self.client.post("/api/session/list", json=body)
        self.assertEqual(response.status_code, 401)

    def test_unary_session_list_with_bearer(self):
        body = client_request("r2", "session/list", {"args": {}})
        response = self.client.post(
            "/api/session/list",
            json=body,
            headers={"authorization": "Bearer test-token"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["result"]["ok"])

    def test_connect_establish_via_http(self):
        registry = self.ctx.get("peers")
        registry.register_launch("srv-launch", {"kind": "observer", "id": "http-obs"})
        body = client_request(
            "r3",
            "connect/establish",
            {"args": {"launchToken": "srv-launch", "interactions": "none"}},
        )
        response = self.client.post(
            "/api/connect/establish",
            json=body,
            headers={"authorization": "Bearer test-token"},
        )
        self.assertEqual(response.status_code, 200)
        value = response.json()["result"]["value"]
        self.assertIn("accessToken", value)

    def test_remote_mux_follow_stream_smoke(self):
        with self.client.websocket_connect(
            "/api/remote.mux",
            headers={"authorization": "Bearer test-token"},
        ) as ws:
            ws.send_text(json.dumps({
                "type": "open",
                "streamId": "mux-smoke-1",
                "endpoint": "remoteAccess/follow",
                "payload": {"args": {}},
            }, separators=(",", ":")))
            saw_baseline = False
            with ThreadPoolExecutor(max_workers=1) as pool:
                for _ in range(30):
                    try:
                        raw = pool.submit(ws.receive_text).result(timeout=2.0)
                    except FutureTimeout:
                        self.fail("remote.mux follow produced no frame within 2s")
                    frame = json.loads(raw)
                    kind = frame.get("type")
                    if kind == "item":
                        value = frame.get("value") or {}
                        if value.get("type") == "baseline":
                            saw_baseline = True
                            break
                    if kind == "error":
                        self.fail(frame)
            self.assertTrue(saw_baseline)
            ws.send_text(json.dumps(
                {"type": "cancel", "streamId": "mux-smoke-1"},
                separators=(",", ":"),
            ))


if __name__ == "__main__":
    unittest.main()