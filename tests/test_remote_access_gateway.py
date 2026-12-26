"""remoteAccess：decide 语义 + WebApi 非 owner 门控。"""
import os
import unittest

from miniharness.core.scope import Context
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.remote_access import install_remote_access
from miniharness.web.api import WebApi


class RemoteAccessGatewayTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="remote-access-gateway")
        self.addCleanup(self.ctx.dispose)
        self.api = WebApi(self.ctx, FakeLlmAdapter())
        self.session_id = self._value(
            self.api.dispatch("session.create", "r1", {"cwd": os.getcwd()}))["sessionId"]
        self.service = self.ctx.get("remoteAccess")
        observer_policy = {
            "bindings": lambda _principal: [
                {
                    "resource": {"kind": "session", "id": self.session_id},
                    "role": {"actions": ["session/state"]},
                },
            ],
        }
        self._dispose_policy = self.service.register_policy("observer", observer_policy)

    def tearDown(self):
        self._dispose_policy()

    def _value(self, response):
        self.assertTrue(response["result"]["ok"], response["result"].get("error"))
        return response["result"]["value"]

    def _error(self, response):
        self.assertFalse(response["result"]["ok"])
        return response["result"]["error"]

    def test_owner_unrestricted(self):
        response = self.api.dispatch(
            "session.prompt", "p1",
            {"sessionId": self.session_id, "mode": "queue", "requestId": "q1",
             "content": [{"type": "text", "text": "hi"}]})
        self.assertTrue(response["result"]["ok"], response["result"])

    def test_observer_denied_without_binding_action(self):
        principal = {"kind": "observer", "id": "obs-1"}
        response = self.api.dispatch(
            "session.prompt", "p2",
            {"sessionId": self.session_id, "mode": "queue", "requestId": "q2",
             "content": [{"type": "text", "text": "no"}]},
            principal=principal)
        error = self._error(response)
        self.assertEqual(error["code"], "remote-access/denied")
        self.assertEqual(error["details"]["reason"], "no-allow")

    def test_observer_allowed_on_session_state(self):
        principal = {"kind": "observer", "id": "obs-1"}
        response = self.api.dispatch(
            "session.state", "s1", {"sessionId": self.session_id}, principal=principal)
        self.assertTrue(response["result"]["ok"], response["result"])

    def test_decide_no_policy_kind(self):
        decision = self.service.decide({
            "principal": {"kind": "guest"},
            "action": "session/state",
            "resources": [{"kind": "global"}],
            "args": {},
        })
        self.assertEqual(decision, {"kind": "deny", "reason": "no-allow"})


class RemoteAccessInstallTest(unittest.TestCase):
    def test_install_idempotent(self):
        ctx = Context(name="ra-idempotent")
        self.addCleanup(ctx.dispose)
        first = install_remote_access(ctx)
        second = install_remote_access(ctx)
        self.assertIs(first, second)


if __name__ == "__main__":
    unittest.main()