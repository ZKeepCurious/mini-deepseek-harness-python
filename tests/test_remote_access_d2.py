"""D2 remote-access：Peer、connect、列表过滤、$events 门控。"""
import os
import unittest

from miniharness.core.scope import Context
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.peer_context import GatewayPeer, gateway_peer
from miniharness.web.api import WebApi
from miniharness.web.events import RemoteEventRegistry


class RemoteAccessD2Test(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="remote-access-d2")
        self.addCleanup(self.ctx.dispose)
        self.api = WebApi(self.ctx, FakeLlmAdapter())
        self.registry = self.ctx.get("peers")
        self.registry.register_launch("launch-1", {"kind": "observer", "id": "o1"})
        self.session_id = self._value(
            self.api.dispatch("session.create", "r1", {"cwd": os.getcwd()}))["sessionId"]
        self.other_id = self._value(
            self.api.dispatch("session.create", "r2", {"cwd": os.getcwd()}))["sessionId"]
        policy = {
            "bindings": lambda _p: [
                {
                    "resource": {"kind": "global"},
                    "role": {"actions": ["session/list", "session/search"]},
                },
                {
                    "resource": {"kind": "session", "id": self.session_id},
                    "role": {"actions": ["session/list", "session/state", "event:api-session/added"]},
                },
            ],
        }
        self._dispose_policy = self.ctx.get("remoteAccess").register_policy("observer", policy)

    def tearDown(self):
        self._dispose_policy()

    def _value(self, response):
        self.assertTrue(response["result"]["ok"], response["result"].get("error"))
        return response["result"]["value"]

    def test_connect_establish_access_token(self):
        value = self._value(self.api.dispatch(
            "connect/establish", "c1",
            {"launchToken": "launch-1", "interactions": "answer"}))
        self.assertIn("accessToken", value)
        self.assertEqual(value["principal"]["kind"], "observer")
        peers = self.ctx.get("peers")
        self.assertTrue(peers.accepts_bearer(value["accessToken"]))

    def test_observer_session_list_filtered(self):
        principal = {"kind": "observer", "id": "o1"}
        items = self._value(self.api.dispatch("session/list", "l1", {}, principal=principal))[
            "items"
        ]
        ids = {item["sessionId"] for item in items}
        self.assertIn(self.session_id, ids)
        self.assertNotIn(self.other_id, ids)

    def test_events_emit_filtered_for_observer_client(self):
        import asyncio

        events = RemoteEventRegistry(home=os.getcwd())
        observer = GatewayPeer("obs", {"kind": "observer", "id": "o1"}, "answer")
        from miniharness.web.events import _ClientQueue

        class _Queue(_ClientQueue):
            def __init__(self, id_, peer):
                self.id = id_
                self.peer = peer
                self._frames: list[dict] = []
                self._waiter = None
                self.closed = False
                self._loop = None

            def _wake(self) -> None:
                pass

        allowed = _Queue("c-allow", observer)
        events._clients[allowed.id] = allowed
        events._remote_access = self.ctx.get("remoteAccess")
        events.broadcast("api-session/added", {"sessionId": self.session_id, "updatedAt": 0})
        events.broadcast("api-session/added", {"sessionId": self.other_id, "updatedAt": 0})
        self.assertEqual(len(allowed._frames), 1)
        self.assertEqual(allowed._frames[0]["args"][0]["sessionId"], self.session_id)

    def test_events_open_requires_answer_capability(self):
        import asyncio

        from miniharness.web.events import EventSourceFailure

        events = RemoteEventRegistry(home=os.getcwd())
        none_peer = GatewayPeer("none", {"kind": "observer", "id": "o1"}, "none")

        async def run():
            with gateway_peer(none_peer):
                gen = events.open({"args": {}})
                with self.assertRaises(EventSourceFailure) as caught:
                    await gen.__anext__()
                self.assertEqual(caught.exception.code, "gateway/interactions-forbidden")

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()