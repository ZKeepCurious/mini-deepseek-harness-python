"""仓库随附 path 插件示例：inspect/install 与行为契约。"""
import os
import tempfile
import unittest
from pathlib import Path

from miniharness.boot import boot
from miniharness.boot.config_editor import install_config_editor
from miniharness.boot.plugin_manager import install_plugin_manager
from miniharness.boot.profile import PROFILE_PATCH_FILENAME, init_profile, resolve_profile_dir
from miniharness.core.tools import ToolExec, ToolRegistry
_REPO_ROOT = Path(__file__).resolve().parents[1]
_EXAMPLES = _REPO_ROOT / "examples" / "plugins"
_HELLO = _EXAMPLES / "hello-bundle"
_ECHO = _EXAMPLES / "echo-tool-bundle"


class PluginExamplesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.abspath(self._tmp.name)
        self.config_file = os.path.join(self.home, "cordis.yml")
        with open(self.config_file, "w", encoding="utf-8") as handle:
            handle.write("plugins: []\n")
        self.ctx, _ = boot(self.config_file)
        self.addCleanup(self.ctx.dispose)
        profile_dir = resolve_profile_dir("web", self.home)
        init_profile(profile_dir, [])
        self.patch_path = os.path.join(profile_dir, PROFILE_PATCH_FILENAME)
        self.editor = install_config_editor(
            self.ctx, profile_dir=profile_dir, patch_path=self.patch_path, home=self.home)
        self.manager = install_plugin_manager(self.ctx, self.editor)

    def test_examples_directories_exist(self):
        self.assertTrue(_HELLO.is_dir(), _HELLO)
        self.assertTrue(_ECHO.is_dir(), _ECHO)

    def test_install_hello_bundle_from_examples_tree(self):
        spec = f"path:{_HELLO.resolve()}"
        accepted = self.manager.inspect(spec)
        self.assertEqual(accepted["status"], "accepted", accepted)
        result = self.manager.install_bundle(
            spec,
            {"expected": {"name": "hello-bundle", "version": "1.0.0"}},
        )
        self.assertEqual(result["application"], "applied", result)
        greet = self.ctx.get("hello-bundle")
        self.assertIsNotNone(greet)
        self.assertEqual(greet("world"), "Hello from the tutorial bundle, world!")

    def test_install_echo_tool_bundle_registers_tool(self):
        reg = ToolRegistry(self.ctx)
        spec = f"path:{_ECHO.resolve()}"
        result = self.manager.install_bundle(
            spec,
            {"expected": {"name": "echo-tool-bundle", "version": "1.0.0"}},
        )
        self.assertEqual(result["application"], "applied", result)
        tool = reg.resolve("bundle_echo")
        self.assertIsNotNone(tool)
        value = tool.execute({"message": "ping"}, ToolExec())
        if hasattr(value, "__await__"):
            raise AssertionError("bundle_echo must be synchronous in the example")
        self.assertEqual(value["text"], "tutorial: ping")

    def test_built_in_example_plugins_still_loads(self):
        self.ctx.dispose()
        config_file = os.path.join(self.home, "builtin.yml")
        with open(config_file, "w", encoding="utf-8") as handle:
            handle.write(
                "plugins:\n"
                "  - id: greeter\n"
                "    module: miniharness.example_plugins\n"
                "    config:\n"
                "      greeting: hi\n")
        ctx, _ = boot(config_file)
        self.addCleanup(ctx.dispose)
        self.assertEqual(ctx.get("greeter")("you"), "hi, you!")


if __name__ == "__main__":
    unittest.main()