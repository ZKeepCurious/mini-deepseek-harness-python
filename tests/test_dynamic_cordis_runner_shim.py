"""dynamicCordisRunner/* → pluginRuntime 薄 shim。"""
import os
import tempfile
import unittest

from miniharness.boot import boot
from miniharness.boot.config_editor import install_config_editor
from miniharness.boot.plugin_manager import install_plugin_manager
from miniharness.boot.profile import PROFILE_PATCH_FILENAME, init_profile, resolve_profile_dir
from miniharness.extensions.dynamic_cordis_runner_shim import install_dynamic_cordis_runner_shim
from miniharness.extensions.plugin_runtime import PluginRuntimeFault, install_plugin_runtime
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_HELLO = os.path.join(_REPO_ROOT, "examples", "plugins", "hello-bundle")


class DynamicCordisRunnerShimTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.abspath(self._tmp.name)
        config_file = os.path.join(self.home, "cordis.yml")
        with open(config_file, "w", encoding="utf-8") as handle:
            handle.write("plugins: []\n")
        self.ctx, _ = boot(config_file)
        self.addCleanup(self.ctx.dispose)
        profile_dir = resolve_profile_dir("web", self.home)
        init_profile(profile_dir, [])
        patch_path = os.path.join(profile_dir, PROFILE_PATCH_FILENAME)
        editor = install_config_editor(
            self.ctx, profile_dir=profile_dir, patch_path=patch_path, home=self.home)
        self.manager = install_plugin_manager(self.ctx, editor)
        install_plugin_runtime(self.ctx, allow_define=False)
        self.shim = install_dynamic_cordis_runner_shim(self.ctx)
        self.api = WebApi(self.ctx, FakeLlmAdapter())
        self.session_id = "sess-shim-1"

    def _install_hello(self):
        spec = f"path:{os.path.abspath(_HELLO)}"
        outcome = self.manager.install_bundle(
            spec, {"expected": {"name": "hello-bundle", "version": "1.0.0"}})
        self.assertEqual(outcome["application"], "applied", outcome)

    def test_inventory_maps_spr_rows(self):
        self._install_hello()
        rows = self.shim.inventory()
        self.assertTrue(any(row["pluginId"] == "hello-bundle" for row in rows))
        row = next(item for item in rows if item["pluginId"] == "hello-bundle")
        self.assertFalse(row["packages"][0]["hasClientHalf"])
        self.assertTrue(row["packages"][0]["hasHostHalf"])

    def test_get_client_code_rejects(self):
        with self.assertRaises(PluginRuntimeFault) as raised:
            self.shim.get_client_code(self.session_id, "p1", "run-1")
        self.assertEqual(raised.exception.code, "plugin-runtime/no-client-half")

    def test_web_inventory_route_registered(self):
        self.assertIn(
            "dynamicCordisRunner/inventory",
            WebApi.ROUTES,
        )

    def test_run_host_half_and_invoke_borrowed(self):
        self._install_hello()
        host = self.shim.run_host_half(
            self.session_id, "hello-bundle", "1.0.0", "run", None, False)
        self.assertTrue(host.get("ok"), host)
        run_id = host["pluginRunId"]
        invoked = self.shim.invoke(
            "hello-bundle", run_id, "hello-bundle", {"name": "shim"})
        self.assertTrue(invoked.get("ok"), invoked)
        self.assertIn("Hello", str(invoked.get("value")))

    def test_sync_and_inspect_stubs(self):
        self.assertIsNone(self.shim.sync_inspect_manifest([]))
        self.assertEqual(
            self.shim.resolve_inspect_query("s1", "q", {"ok": True, "data": {}}),
            {"accepted": False},
        )
        self.assertEqual(
            self.shim.resolve_request_run("req", {"ok": True}),
            {"accepted": False},
        )


if __name__ == "__main__":
    unittest.main()