"""web/launcher 绑定与 host 纪律。"""
import os
import unittest

from miniharness.core.scope import Context
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.launcher import (
    assemble_web_api,
    resolve_web_bind,
    validate_listen_host,
    uvicorn_options,
)


class WebLauncherTest(unittest.TestCase):
    def test_uvicorn_ws_heartbeat_defaults(self):
        opts = uvicorn_options()
        self.assertEqual(opts["ws_ping_interval"], 2.0)
        self.assertEqual(opts["ws_ping_timeout"], 4.0)

    def test_rejects_wildcard_host(self):
        for host in ("0.0.0.0", "::ffff:0.0.0.0"):
            with self.subTest(host=host):
                with self.assertRaises(SystemExit):
                    validate_listen_host(host)

    def test_non_loopback_requires_token(self):
        token = os.environ.get("MINIHARNESS_WEB_TOKEN")
        os.environ.pop("MINIHARNESS_WEB_TOKEN", None)
        try:
            with self.assertRaises(SystemExit):
                validate_listen_host("192.168.1.5")
        finally:
            if token is not None:
                os.environ["MINIHARNESS_WEB_TOKEN"] = token

    def test_resolve_default_loopback(self):
        saved_port = os.environ.pop("MINIHARNESS_WEB_PORT", None)
        saved_host = os.environ.pop("MINIHARNESS_WEB_HOST", None)
        try:
            host, port = resolve_web_bind()
            self.assertEqual(host, "127.0.0.1")
            self.assertEqual(port, 0)
        finally:
            if saved_port is not None:
                os.environ["MINIHARNESS_WEB_PORT"] = saved_port
            if saved_host is not None:
                os.environ["MINIHARNESS_WEB_HOST"] = saved_host

    def test_assemble_web_api(self):
        ctx = Context(name="launcher-assemble")
        self.addCleanup(ctx.dispose)
        adapter = FakeLlmAdapter()
        api = assemble_web_api(ctx, adapter)
        self.assertIs(api.adapter, adapter)
        self.assertIs(api.ctx, ctx)


if __name__ == "__main__":
    unittest.main()