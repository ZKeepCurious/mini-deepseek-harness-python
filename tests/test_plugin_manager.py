"""boot plugin-manager（对齐 packages/boot/plugin-manager/src/index.ts 的 mini 子集）。"""
import os
import tempfile
import unittest

from miniharness.boot import boot
from miniharness.boot.config_editor import install_config_editor
from miniharness.boot.plugin_manager import install_plugin_manager
from miniharness.boot.profile_compatibility import PROFILE_COMPATIBILITY_FILENAME
from miniharness.core.version import __version__
from miniharness.boot.profile import (
    PROFILE_PATCH_FILENAME,
    init_profile,
    load_profile_directory,
    resolve_profile_dir,
)
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi
from miniharness.web.args import BoundaryReject, validate_args


class PluginManagerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.abspath(self._tmp.name)
        self.config_file = os.path.join(self.home, "cordis.yml")
        with open(self.config_file, "w", encoding="utf-8") as handle:
            handle.write(
                "plugins:\n"
                "  - id: greeter\n"
                "    module: miniharness.example_plugins\n"
                "    config:\n"
                "      greeting: hi\n")
        self.ctx, _ = boot(self.config_file)
        self.addCleanup(self.ctx.dispose)
        profile_dir = resolve_profile_dir("web", self.home)
        init_profile(profile_dir, [])
        self.patch_path = os.path.join(profile_dir, PROFILE_PATCH_FILENAME)
        self.editor = install_config_editor(
            self.ctx, profile_dir=profile_dir, patch_path=self.patch_path,
            home=self.home)
        self.manager = install_plugin_manager(self.ctx, self.editor)

    def _row(self, entry_id="include:greeter"):
        return next(item for item in self.manager.list_plugins()
                    if item["entryId"] == entry_id)

    def _patch_rows(self):
        profile = load_profile_directory("miniharness",
                                         os.path.dirname(self.patch_path))
        return [row for row in profile.patches if row.get("id") == "greeter"]

    def test_list_plugins_projects_addressable_patch_target(self):
        row = self._row()
        self.assertEqual(row["moduleName"], "miniharness.example_plugins")
        self.assertTrue(row["enabled"])
        self.assertEqual(row["patchId"], "greeter")
        self.assertNotIn("readOnlyReason", row)
        self.assertEqual(row["fiberPhase"], "active")

    def test_set_plugin_enabled_disables_and_reenables(self):
        events = []
        self.ctx.on("plugin-manager/changed", events.append, global_=True)
        result = self.manager.set_plugin_enabled("include:greeter", False)
        self.assertTrue(result["changed"])
        self.assertEqual(result["application"], "applied")
        self.assertNotIn("error", result)
        self.assertEqual(self._patch_rows(), [{"id": "greeter", "disabled": True}])
        self.assertIsNone(self.ctx.get("greeter"))
        self.assertFalse(self._row()["enabled"])
        self.assertEqual(events, [{"reason": "plugin"}])

        again = self.manager.set_plugin_enabled("include:greeter", False)
        self.assertFalse(again["changed"])
        self.assertEqual(again["application"], "applied")

        result = self.manager.set_plugin_enabled("include:greeter", True)
        self.assertTrue(result["changed"])
        self.assertEqual(result["application"], "applied")
        self.assertEqual(self._patch_rows(), [{"id": "greeter", "disabled": False}])
        self.assertEqual(self.ctx.get("greeter")("x"), "hi, x!")
        self.assertTrue(self._row()["enabled"])

    def test_unknown_plugin_is_reported_not_raised(self):
        result = self.manager.set_plugin_enabled("include:missing", False)
        self.assertFalse(result["changed"])
        self.assertEqual(result["application"], "failed")
        self.assertEqual(result["error"], {"code": "unknown-plugin"})

    def test_install_is_idempotent(self):
        self.assertIs(install_plugin_manager(self.ctx, self.editor), self.manager)

    def test_web_endpoints_dispatch_through_api(self):
        api = WebApi(self.ctx, FakeLlmAdapter())
        listed = api.dispatch("pluginManager/listPlugins", "r1", {})
        self.assertTrue(listed["result"]["ok"], listed["result"])
        rows = listed["result"]["value"]
        by_id = {row["entryId"]: row for row in rows}
        self.assertTrue(by_id["include:greeter"]["enabled"])
        self.assertEqual(by_id["include"]["readOnlyReason"], "unaddressable")
        inventory = api.dispatch("pluginInventory/list", "r1b", {})
        self.assertTrue(inventory["result"]["value"]["managementAvailable"])
        disabled = api.dispatch("pluginManager/setPluginEnabled", "r2",
                                {"id": "include:greeter", "enabled": False})
        self.assertTrue(disabled["result"]["ok"], disabled["result"])
        self.assertTrue(disabled["result"]["value"]["changed"])
        self.assertIsNone(self.ctx.get("greeter"))
        missing = api.dispatch("pluginManager/setPluginEnabled", "r3",
                               {"id": "include:missing", "enabled": False})
        self.assertTrue(missing["result"]["ok"])
        self.assertEqual(missing["result"]["value"]["error"],
                         {"code": "unknown-plugin"})

    def test_args_boundary_matches_wire_contract(self):
        validate_args("pluginManager/listPlugins", {})
        validate_args("pluginManager/setPluginEnabled",
                      {"id": "include:greeter", "enabled": False})
        with self.assertRaises(BoundaryReject) as caught:
            validate_args("pluginManager/setPluginEnabled", {"id": "include:greeter"})
        self.assertEqual(caught.exception.code, "gateway/arguments-invalid")
        with self.assertRaises(BoundaryReject) as caught:
            validate_args("pluginManager/setPluginEnabled",
                          {"id": "include:greeter", "enabled": "yes"})
        self.assertEqual(caught.exception.code, "gateway/input-invalid")
        validate_args("pluginManager/inspect", {"spec": "path:/tmp/plugin"})
        validate_args("pluginManager/installBundle", {"spec": "python:demo"})
        validate_args("pluginManager/cancelInstall", {"requestId": "r1"})
        validate_args("pluginManager/waitForInstall", {"requestId": "r1"})
        validate_args("pluginManager/listBundles", {})
        validate_args("pluginManager/listVersionExemptions", {})
        validate_args("pluginManager/setVersionExemption", {
            "packageVersion": "demo-pkg@1.0.0",
            "runtimeVersion": __version__,
            "enabled": True,
            "acceptRisk": True,
        })
        validate_args("pluginManager/registries", {})
        validate_args("pluginManager/listVersions", {"name": "path-greeter"})
        validate_args("pluginManager/readBundleDetail",
                      {"name": "path-greeter", "language": "en"})
        validate_args("pluginManager/removeBundle", {"name": "path-greeter"})
        validate_args("pluginManager/setBundleEnabled",
                      {"name": "path-greeter", "enabled": True})
        validate_args("pluginManager/updateBundle",
                      {"name": "path-greeter", "version": "2.0.0"})
        validate_args("actionCards/act",
                      {"agentId": "a1", "cardId": "c1", "verb": "dismiss"})
        validate_args("mcpManager/previewImport", {"path": "/abs/config.json"})

    def _path_plugin(self):
        directory = os.path.join(self.home, "path-plugin")
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, "plugin.yaml"), "w", encoding="utf-8") as handle:
            handle.write(
                "id: path-greeter\n"
                "module: path_greeter\n"
                "version: 1.0.0\n"
                "description: path install sample\n")
        with open(os.path.join(directory, "path_greeter.py"), "w", encoding="utf-8") as handle:
            handle.write(
                "def apply(ctx, **config):\n"
                "    ctx.provide('path-greeter', True)\n")
        return directory

    def test_inspect_accepts_path_and_refuses_npm(self):
        directory = self._path_plugin()
        accepted = self.manager.inspect(f"path:{directory}")
        self.assertEqual(accepted["status"], "accepted")
        self.assertEqual(accepted["kind"], "path")
        self.assertEqual(accepted["name"], "path-greeter")
        self.assertEqual(accepted["version"], "1.0.0")
        refused = self.manager.inspect("npm:@scope/demo")
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(refused["problem"], "not-a-bundle")
        already = self.manager.inspect("python:miniharness.example_plugins")
        self.assertEqual(already["status"], "refused")
        self.assertEqual(already["problem"], "already-installed")

    def test_install_path_bundle_writes_profile_and_lists_bundle(self):
        directory = self._path_plugin()
        states = []
        self.ctx.on("plugin-manager/install-state", states.append, global_=True)
        result = self.manager.install_bundle(
            f"path:{directory}",
            {"requestId": "req-1", "expected": {"name": "path-greeter", "version": "1.0.0"}},
        )
        self.assertTrue(result["changed"], result)
        self.assertEqual(result["application"], "applied")
        self.assertEqual(result["bundle"], "path-greeter")
        self.assertEqual(result["version"], "1.0.0")
        self.assertEqual([item["phase"] for item in states], ["installing", "applying"])
        self.assertIs(self.ctx.get("path-greeter"), True)
        profile = load_profile_directory("miniharness", os.path.dirname(self.patch_path))
        self.assertTrue(
            any(isinstance(row, dict) and "insert" in row for row in profile.patches),
            profile.patches)
        bundles = self.manager.list_bundles(["path-greeter"])
        self.assertEqual(len(bundles), 1)
        self.assertTrue(bundles[0]["installed"])
        self.assertTrue(bundles[0]["enabled"])
        again = self.manager.inspect(f"path:{directory}")
        self.assertEqual(again["problem"], "already-installed")

    def test_install_unexpected_package_fails_without_write(self):
        directory = self._path_plugin()
        result = self.manager.install_bundle(
            f"path:{directory}",
            {"expected": {"name": "other"}},
        )
        self.assertEqual(result["application"], "failed")
        self.assertEqual(result["error"], {"code": "unexpected-package"})
        self.assertIsNone(self.ctx.get("path-greeter"))

    def test_cancel_and_wait_when_idle(self):
        self.assertEqual(self.manager.cancel_install("missing"), {"status": "not-running"})
        waiting = self.manager.wait_for_install("missing")
        self.assertEqual(waiting["application"], "failed")
        self.assertEqual(waiting["error"], {"code": "not-running"})

    def test_web_install_endpoints(self):
        api = WebApi(self.ctx, FakeLlmAdapter())
        directory = self._path_plugin()
        inspected = api.dispatch("pluginManager/inspect", "r4",
                                 {"spec": f"path:{directory}"})
        self.assertTrue(inspected["result"]["ok"], inspected["result"])
        self.assertEqual(inspected["result"]["value"]["status"], "accepted")
        installed = api.dispatch("pluginManager/installBundle", "r5", {
            "spec": f"path:{directory}",
            "requestId": "web-1",
            "expected": {"name": "path-greeter", "version": "1.0.0"},
        })
        self.assertTrue(installed["result"]["ok"], installed["result"])
        self.assertEqual(installed["result"]["value"]["application"], "applied")
        listed = api.dispatch("pluginManager/listBundles", "r6",
                              {"names": ["path-greeter"]})
        self.assertEqual(listed["result"]["value"][0]["name"], "path-greeter")

    def test_version_exemptions_round_trip(self):
        empty = self.manager.list_version_exemptions()
        self.assertEqual(empty["exemptions"], {})
        self.assertEqual(empty["warnings"], [])
        denied = self.manager.set_version_exemption(
            "demo-pkg@1.0.0", __version__, True, accept_risk=False)
        self.assertEqual(denied["application"], "failed")
        granted = self.manager.set_version_exemption(
            "demo-pkg@1.0.0", __version__, True, accept_risk=True)
        self.assertTrue(granted["changed"])
        self.assertEqual(granted["application"], "applied")
        compat_path = os.path.join(
            self.editor._profile_dir, PROFILE_COMPATIBILITY_FILENAME)
        self.assertTrue(os.path.isfile(compat_path))
        read_back = self.manager.list_version_exemptions()
        self.assertEqual(read_back["exemptions"]["demo-pkg@1.0.0"], [__version__])

    def test_registries_and_list_versions(self):
        registries = self.manager.registries()
        self.assertIsNone(registries["registry"])
        self.assertEqual(registries["fallbackRegistries"], [])
        self.assertIsNone(registries["resolved"])
        refused = self.manager.list_versions("greeter")
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(refused["problem"], "not-updatable")

    def test_extended_web_endpoints(self):
        directory = self._path_plugin()
        with open(os.path.join(directory, "README.md"), "w", encoding="utf-8") as handle:
            handle.write("# Path greeter\n")
        self.manager.install_bundle(f"path:{directory}")
        api = WebApi(self.ctx, FakeLlmAdapter())
        reg = api.dispatch("pluginManager/registries", "r7", {})
        self.assertTrue(reg["result"]["ok"])
        versions = api.dispatch("pluginManager/listVersions", "r8",
                                {"name": "path-greeter"})
        self.assertEqual(versions["result"]["value"]["status"], "listed")
        detail = api.dispatch("pluginManager/readBundleDetail", "r9", {
            "name": "path-greeter", "language": "en",
        })
        self.assertEqual(detail["result"]["value"]["status"], "found")
        self.assertIn("Path greeter", detail["result"]["value"]["markdown"])
        unknown = api.dispatch("pluginManager/readBundleDetail", "r9b", {
            "name": "missing-bundle", "language": "en",
        })
        self.assertFalse(unknown["result"]["ok"])
        self.assertEqual(unknown["result"]["error"]["code"],
                         "plugin-manager/unknown-bundle")
        disabled = api.dispatch("pluginManager/setBundleEnabled", "r10", {
            "name": "path-greeter", "enabled": False,
        })
        self.assertTrue(disabled["result"]["ok"])
        self.assertTrue(disabled["result"]["value"]["changed"])
        update = api.dispatch("pluginManager/updateBundle", "r11", {
            "name": "path-greeter", "version": "2.0.0",
        })
        self.assertEqual(update["result"]["value"]["step"], "check")
        removed = api.dispatch("pluginManager/removeBundle", "r12", {
            "name": "path-greeter",
        })
        self.assertTrue(removed["result"]["ok"])
        self.assertTrue(removed["result"]["value"]["changed"])
        self.assertIsNone(self.ctx.get("path-greeter"))
        exemptions = api.dispatch("pluginManager/listVersionExemptions", "r13", {})
        self.assertTrue(exemptions["result"]["ok"])


if __name__ == "__main__":
    unittest.main()
