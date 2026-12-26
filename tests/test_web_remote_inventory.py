"""D4：Remote 面与 args 规格闭合（ROUTES + 流 endpoint ⊆ _SPECS）。"""
import unittest

from miniharness.core.scope import Context
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi
from miniharness.web.args import _SPECS
from miniharness.web.stream_protocol import REMOTE_EVENT_RESULT_ENDPOINT


class WebRemoteInventoryTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="web-remote-inventory")
        self.addCleanup(self.ctx.dispose)
        self.api = WebApi(self.ctx, FakeLlmAdapter())

    def test_unary_routes_have_boundary_specs(self):
        missing = sorted(set(self.api.ROUTES) - set(_SPECS))
        self.assertEqual(missing, [], f"missing args specs for: {missing}")

    def test_stream_endpoints_have_boundary_specs(self):
        streams = set(self.api.gateway.stream_kinds())
        streams.discard("$events")
        missing = sorted(streams - set(_SPECS))
        self.assertEqual(missing, [], f"missing stream args specs: {missing}")

    def test_events_result_is_server_special_not_route(self):
        self.assertNotIn(REMOTE_EVENT_RESULT_ENDPOINT, self.api.ROUTES)
        self.assertIn(REMOTE_EVENT_RESULT_ENDPOINT, _SPECS)

    def test_call_resources_covers_all_routes(self):
        from miniharness.web.call_resources import call_resources

        def minimal_args(endpoint: str) -> dict[str, object]:
            if endpoint in ("session/list", "session/search", "session/create", "connect/establish"):
                return {}
            if endpoint == "session/events":
                return {"address": {"kind": "session", "sessionId": "session-inv"}}
            if endpoint.startswith("session/"):
                base: dict[str, object] = {"sessionId": "session-inv"}
                if endpoint == "session/rename":
                    base["title"] = "t"
                if endpoint == "session/prompt":
                    base.update({"requestId": "r", "mode": "queue", "content": []})
                if endpoint == "session/selectModel":
                    return {"sessionId": "session-inv", "provider": "p", "model": "m"}
                return base
            if endpoint.startswith("workspace/"):
                if endpoint in (
                        "workspace/create",
                        "workspace/initializeDefault",
                        "workspace/checkResources",
                        "workspace/updateEnvironment",
                ):
                    if endpoint == "workspace/create":
                        return {"path": "/tmp"}
                    if endpoint == "workspace/checkResources":
                        return {"resources": []}
                    if endpoint == "workspace/updateEnvironment":
                        return {"environmentId": "env-1", "resources": []}
                    return {}
                if endpoint == "workspace/archiveAllSessions":
                    return {"workspaceId": "ws-inv"}
                return {"workspaceId": "ws-inv", "sessionId": "session-inv"}
            if endpoint == "terminal/handBack":
                return {"agentId": "session-inv", "id": "term-1", "confirmed": True}
            if endpoint.startswith(("terminal/", "job/", "fileUploads/", "goals/",
                                    "commands/", "userQuestions/", "sessionFeedback/",
                                    "messageFeedback/", "fileReferences/")):
                return {"agentId": "session-inv", "sessionId": "session-inv"}
            if endpoint == "workspaceFiles/search":
                return {"workspaceFileScopeId": "session-inv", "query": "foo"}
            if endpoint.startswith("workspaceFiles/"):
                return {"workspaceFileScopeId": "session-inv", "path": "."}
            if endpoint.startswith("desktopFiles/"):
                return {"path": "/tmp"}
            if endpoint.startswith("account/"):
                if endpoint == "account/startSignIn":
                    return {
                        "client": {},
                        "callbackOrigin": "http://localhost",
                        "loginSource": "web",
                    }
                return {"client": {}}
            if endpoint.startswith("schedule/"):
                return {"sessionId": "session-inv", "id": "sched-1", "limit": 10}
            return {}

        for endpoint in self.api.ROUTES:
            resources = call_resources(endpoint, minimal_args(endpoint))
            self.assertIsNotNone(resources, endpoint)


if __name__ == "__main__":
    unittest.main()