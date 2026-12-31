"""服务端插件运行时（SPR）契约与行为验收。"""
import os
import tempfile
import unittest
from pathlib import Path

from miniharness.boot import boot
from miniharness.boot.config_editor import install_config_editor
from miniharness.boot.plugin_install import load_plugin_manifest, parse_runtime_policy
from miniharness.boot.plugin_manager import install_plugin_manager
from miniharness.boot.profile import PROFILE_PATCH_FILENAME, init_profile, resolve_profile_dir
from miniharness.extensions.plugin_runtime import (
    PluginRuntimeFault,
    install_plugin_runtime,
)
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi
from miniharness.web.args import validate_args, wrap_typert_request

_REPO = Path(__file__).resolve().parents[1]
_HELLO = _REPO / "examples" / "plugins" / "hello-bundle"


class PluginRuntimeTest(unittest.TestCase):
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
        self.runtime = install_plugin_runtime(self.ctx, allow_define=False)
        self.api = WebApi(self.ctx, FakeLlmAdapter())
        self.session_id = "sess-spr-1"

    def _ok(self, frame: dict):
        self.assertEqual(frame["type"], "server-response", frame)
        result = frame["result"]
        self.assertTrue(result["ok"], result)
        return result["value"]

    def _install_hello(self):
        spec = f"path:{_HELLO.resolve()}"
        outcome = self.manager.install_bundle(
            spec, {"expected": {"name": "hello-bundle", "version": "1.0.0"}})
        self.assertEqual(outcome["application"], "applied", outcome)

    def test_parse_runtime_policy_defaults_and_manifest(self):
        manifest = load_plugin_manifest(str(_HELLO))
        policy = parse_runtime_policy(manifest)
        self.assertEqual(policy["anchor"], "process")
        self.assertEqual(policy["visibility"], "operator")
        self.assertEqual(policy["residency"], "on-demand")
        self.assertIn("hello-bundle", manifest.get("provides", []))

    def test_define_denied_by_default(self):
        with self.assertRaises(PluginRuntimeFault) as raised:
            self.runtime.define({
                "sessionId": self.session_id,
                "name": "x",
                "purpose": "y",
                "module": "miniharness.example_plugins",
            })
        self.assertEqual(raised.exception.code, "plugin-runtime/policy-denied")

    def test_inventory_lists_installed_bundle(self):
        self._install_hello()
        rows = self.runtime.inventory()["rows"]
        ids = {row["pluginId"] for row in rows}
        self.assertIn("hello-bundle", ids)

    def test_activate_invoke_deactivate_installed_borrowed(self):
        self._install_hello()
        self.assertIsNotNone(self.ctx.get("hello-bundle"))
        activated = self.runtime.activate({
            "sessionId": self.session_id,
            "pluginId": "hello-bundle",
        })
        run_id = activated["runId"]
        generation = activated["generation"]
        invoked = self.runtime.invoke({
            "runId": run_id,
            "generation": generation,
            "operationId": "service:hello-bundle",
            "input": {"name": "spr"},
        })
        self.assertTrue(invoked["ok"])
        self.assertEqual(invoked["value"], "Hello from the tutorial bundle, spr!")
        stopped = self.runtime.deactivate({"runId": run_id})
        self.assertEqual(stopped["status"], "stopped")
        self.assertIsNotNone(self.ctx.get("hello-bundle"))

    def test_stale_generation_rejected(self):
        self._install_hello()
        activated = self.runtime.activate({
            "sessionId": self.session_id,
            "pluginId": "hello-bundle",
        })
        with self.assertRaises(PluginRuntimeFault) as raised:
            self.runtime.invoke({
                "runId": activated["runId"],
                "generation": activated["generation"] + 1,
                "operationId": "service:hello-bundle",
                "input": {"name": "x"},
            })
        self.assertEqual(raised.exception.code, "plugin-runtime/stale-generation")

    def test_web_typert_dispatch_end_to_end(self):
        self._install_hello()
        validate_args(
            "pluginRuntime/activate",
            wrap_typert_request({
                "sessionId": self.session_id,
                "pluginId": "hello-bundle",
            }),
        )
        activated = self._ok(self.api.dispatch(
            "pluginRuntime/activate",
            "r-activate",
            {"sessionId": self.session_id, "pluginId": "hello-bundle"},
        ))
        invoked = self._ok(self.api.dispatch(
            "pluginRuntime/invoke",
            "r-invoke",
            {
                "runId": activated["runId"],
                "generation": activated["generation"],
                "operationId": "service:hello-bundle",
                "input": {"name": "api"},
            },
        ))
        self.assertEqual(invoked["value"], "Hello from the tutorial bundle, api!")

    def test_define_allowed_when_configured(self):
        self.ctx.dispose()
        config_file = os.path.join(self.home, "cordis2.yml")
        with open(config_file, "w", encoding="utf-8") as handle:
            handle.write("plugins: []\n")
        ctx, _ = boot(config_file)
        self.addCleanup(ctx.dispose)
        runtime = install_plugin_runtime(ctx, allow_define=True, c_approval="off")
        defined = runtime.define({
            "sessionId": self.session_id,
            "name": "demo",
            "purpose": "test",
            "module": "miniharness.example_plugins",
            "provides": ["greeter"],
        })
        self.assertIn("pluginId", defined)
        self.assertIn("packageId", defined)

    def test_define_requires_approval_by_default(self):
        self.ctx.dispose()
        config_file = os.path.join(self.home, "cordis3.yml")
        with open(config_file, "w", encoding="utf-8") as handle:
            handle.write("plugins: []\n")
        ctx, _ = boot(config_file)
        self.addCleanup(ctx.dispose)
        runtime = install_plugin_runtime(ctx, allow_define=True, c_approval="ask")
        with self.assertRaises(PluginRuntimeFault) as raised:
            runtime.define({
                "sessionId": self.session_id,
                "name": "demo",
                "purpose": "test",
                "module": "miniharness.example_plugins",
            })
        self.assertEqual(raised.exception.code, "plugin-runtime/policy-denied")

    def test_define_with_approval_listener(self):
        self.ctx.dispose()
        config_file = os.path.join(self.home, "cordis4.yml")
        with open(config_file, "w", encoding="utf-8") as handle:
            handle.write("plugins: []\n")
        ctx, _ = boot(config_file)
        self.addCleanup(ctx.dispose)

        def allow(_request, _nxt):
            return "allowed-once"

        ctx.on("approval/request", allow)
        runtime = install_plugin_runtime(ctx, allow_define=True, c_approval="ask")
        defined = runtime.define({
            "sessionId": self.session_id,
            "name": "demo",
            "purpose": "test",
            "module": "miniharness.example_plugins",
            "provides": ["greeter"],
        })
        self.assertIn("pluginId", defined)

    def _patch_hello_residency(self, residency: str) -> None:
        installed = self.manager.installed_plugin_directory("hello-bundle")
        self.assertIsNotNone(installed)
        manifest_path = os.path.join(installed, "plugin.yaml")
        with open(manifest_path, "w", encoding="utf-8") as handle:
            handle.write(
                "id: hello-bundle\n"
                "module: hello_plugin\n"
                "version: 1.0.0\n"
                "provides:\n"
                "  - hello-bundle\n"
                f"runtime:\n"
                f"  anchor: process\n"
                f"  visibility: operator\n"
                f"  residency: {residency}\n"
            )

    def test_lazy_residency_invoke_auto_activate(self):
        self._install_hello()
        self._patch_hello_residency("lazy")
        status = self.runtime.status({"pluginId": "hello-bundle"})
        self.assertEqual(status["status"], "defined")
        invoked = self.runtime.invoke({
            "pluginId": "hello-bundle",
            "sessionId": self.session_id,
            "operationId": "service:hello-bundle",
            "input": {"name": "lazy"},
        })
        self.assertTrue(invoked["ok"])
        self.assertEqual(invoked["value"], "Hello from the tutorial bundle, lazy!")
        status_after = self.runtime.status({"pluginId": "hello-bundle"})
        self.assertEqual(status_after["status"], "running")

    def test_on_demand_rejects_lazy_invoke_path(self):
        self._install_hello()
        with self.assertRaises(PluginRuntimeFault) as raised:
            self.runtime.invoke({
                "pluginId": "hello-bundle",
                "sessionId": self.session_id,
                "operationId": "service:hello-bundle",
                "input": {"name": "x"},
            })
        self.assertEqual(raised.exception.code, "gateway/bad-request")

    def test_eager_residency_auto_activate(self):
        self._install_hello()
        self._patch_hello_residency("eager")
        self.ctx.emit("plugin-manager/changed", {"reason": "test"})
        rows = self.runtime.inventory()["rows"]
        row = next(item for item in rows if item["pluginId"] == "hello-bundle")
        self.assertEqual(row["status"], "running")
        self.assertIn("runId", row)


if __name__ == "__main__":
    unittest.main()