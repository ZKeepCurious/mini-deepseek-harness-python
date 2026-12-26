"""remoteConnection Remote（对齐 packages/client/remote-connection）。"""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from miniharness.core.scope import Context
from miniharness.invocation_context import gateway_invocation
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi
from miniharness.web.args import BoundaryReject, validate_args
from miniharness.web.deployment import WebDeploymentConfig, configure_web_deployment, reset_web_deployment_for_tests
from miniharness.web.remote_connection import (
    RemoteConnectionConfig,
    install_remote_connection,
)
from miniharness.web.remote_connection_errors import RemoteConnectionError


class RemoteConnectionTest(unittest.TestCase):
    def tearDown(self):
        reset_web_deployment_for_tests()

    def setUp(self):
        configure_web_deployment(
            WebDeploymentConfig(
                public_url="https://mini.example.test/app/",
                trusted_hosts=frozenset({"mini.example.test"}),
                tls_certfile=None,
                tls_keyfile=None,
            )
        )
        self.ctx = Context(name="remote-conn")
        self.svc = install_remote_connection(
            self.ctx,
            config=RemoteConnectionConfig(),
        )
        self.api = WebApi(self.ctx, FakeLlmAdapter())

    def _dispatch(self, method: str, args: dict):
        with gateway_invocation(method, {"kind": "owner"}, args):
            return self.api.dispatch(method, "rc-1", args)

    def test_status_and_create_ticket(self):
        with patch.dict(os.environ, {"MINIHARNESS_WEB_TOKEN": "secret-owner-token"}):
            status = self.svc.status(None)
            self.assertEqual(status["availability"], "available")
            self.assertTrue(status["loginUrlAllowed"])
            self.assertEqual(status["ticket"], "none")
            ticket = self.svc.create()
            self.assertIn("id", ticket)
            self.assertIn("url", ticket)
            self.assertIn("lifetimeMs", ticket)
            self.assertEqual(self.svc.status(ticket["id"])["ticket"], "pending")
            self.svc.cancel(ticket["id"])
            self.assertEqual(self.svc.status(ticket["id"])["ticket"], "cancelled")

    def test_pairing_decide(self):
        created = self.svc._pairing.create(
            "https://mini.example.test", "203.0.113.1")
        self.assertIsNotNone(created)
        listing = self.svc.pairing_requests()
        self.assertEqual(len(listing["requests"]), 1)
        result = self.svc.decide_pairing(created["id"], "allow")
        self.assertEqual(result, "approved")
        self.assertEqual(self.svc.decide_pairing(created["id"], "allow"), "approved")
        missing = self.svc.decide_pairing("missing", "deny")
        self.assertEqual(missing, "unavailable")

    def test_login_url_requires_token(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MINIHARNESS_WEB_TOKEN", None)
            conn = self.ctx.get("remoteConnection")
            with self.assertRaises(RemoteConnectionError) as caught:
                with gateway_invocation("remoteConnection/loginUrl", {"kind": "owner"}, {}):
                    conn.login_url()
            self.assertEqual(caught.exception.code, "remote-connection/token-unavailable")

    def test_web_routes_and_owner_gate(self):
        with patch.dict(os.environ, {"MINIHARNESS_WEB_TOKEN": "owner-secret"}):
            status = self._dispatch("remoteConnection/status", {"id": None})
        self.assertTrue(status["result"]["ok"], status["result"])
        self.assertEqual(status["result"]["value"]["availability"], "available")
        with patch.dict(os.environ, {"MINIHARNESS_WEB_TOKEN": "owner-secret"}):
            created = self._dispatch("remoteConnection/create", {})
        self.assertTrue(created["result"]["ok"], created["result"])
        ticket_id = created["result"]["value"]["id"]
        with patch.dict(os.environ, {"MINIHARNESS_WEB_TOKEN": "owner-secret"}):
            login = self._dispatch("remoteConnection/loginUrl", {})
        self.assertTrue(login["result"]["ok"])
        self.assertIn("token=", login["result"]["value"])
        with patch.dict(os.environ, {"MINIHARNESS_WEB_TOKEN": "owner-secret"}):
            pairing = self._dispatch("remoteConnection/pairingRequests", {})
        self.assertEqual(pairing["result"]["value"]["requests"], [])
        denied = self.api.dispatch(
            "remoteConnection/status", "rc-2", {"id": None},
            principal={"kind": "viewer", "id": "v1"},
        )
        self.assertFalse(denied["result"]["ok"])
        self.assertEqual(denied["result"]["error"]["code"], "remote-access/denied")
        with patch.dict(os.environ, {"MINIHARNESS_WEB_TOKEN": "owner-secret"}):
            cancelled = self._dispatch("remoteConnection/cancel", {"id": ticket_id})
        self.assertEqual(cancelled["result"]["value"], "cancelled")

    def test_args_boundary(self):
        validate_args("remoteConnection/status", {"id": None})
        validate_args("remoteConnection/create", {})
        validate_args("remoteConnection/loginUrl", {})
        validate_args("remoteConnection/cancel", {"id": "t1"})
        validate_args("remoteConnection/pairingRequests", {})
        validate_args("remoteConnection/decidePairing",
                      {"id": "p1", "decision": "allow"})
        with self.assertRaises(BoundaryReject):
            validate_args("remoteConnection/status", {})


if __name__ == "__main__":
    unittest.main()