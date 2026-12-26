"""040 K/L 余面 — 可自动化验收切片（非 Lexical / npm 真安装）。

清单：status/mini-harness/040-kl-remainder-audit.md
"""
from __future__ import annotations

import os
import unittest

from miniharness.boot.plugin_install import inspect_spec
from miniharness.core.scope import Context
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.office_to_pdf import OfficeToPdfFault, OfficeToPdfService, resolve_soffice
from miniharness.protocol.sdk import SdkRuntime


class _FakeWorkspaceFiles:
    def stat(self, scope, path):
        del scope
        return {"absolutePath": path, "version": 1}

    def read_bytes(self, scope, path, opts):
        del scope, path, opts
        return {"data": b"fake"}


class PilotKLPluginCarrierTest(unittest.TestCase):
    """K2 / I2：npm·git·tarball 预检拒绝（非假装 pnpm 安装）。"""

    def test_inspect_refuses_npm_spec(self):
        refused = inspect_spec("npm:@scope/pkg")
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(refused["problem"], "not-a-bundle")


class PilotKLSdkWireTest(unittest.TestCase):
    """K2：SDK JSON-RPC 运行服务 initialize 稳定标识。"""

    def test_initialize_server_info_name(self):
        runtime = SdkRuntime(FakeLlmAdapter())
        payload = runtime.handle(
            "initialize",
            {"cwd": os.getcwd(), "provider": "fake", "model": "fake-model"},
        )
        self.assertEqual(payload["serverInfo"]["name"], SdkRuntime.WIRE_NAME)


class PilotKLOfficeEngineTest(unittest.TestCase):
    """K/L · J2：无 LibreOffice 时 render fail-closed。"""

    def test_render_engine_unavailable_when_soffice_absent(self):
        if resolve_soffice() is not None:
            self.skipTest("soffice available on PATH — engine-unavailable path not exercised")
        ctx = Context(name="kl-office")
        self.addCleanup(ctx.dispose)
        service = OfficeToPdfService(ctx)
        with self.assertRaises(OfficeToPdfFault) as caught:
            service.render(_FakeWorkspaceFiles(), {}, "report.docx")
        self.assertEqual(caught.exception.code, "office-to-pdf/engine-unavailable")


if __name__ == "__main__":
    unittest.main()