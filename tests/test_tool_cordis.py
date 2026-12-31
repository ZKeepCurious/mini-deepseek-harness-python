"""tool-cordis 族 → SPR / cordisInspect。"""
import json
import os
import tempfile
import unittest
from pathlib import Path

from miniharness.boot import boot
from miniharness.boot.config_editor import install_config_editor
from miniharness.boot.plugin_manager import install_plugin_manager
from miniharness.boot.profile import PROFILE_PATCH_FILENAME, init_profile, resolve_profile_dir
from miniharness.core.agent_loop.agent import AgentLoop
from miniharness.core.agents import install_agents
from miniharness.core.session import Session
from miniharness.core.session_store import install_sessions
from miniharness.core.tools import ToolExec, ToolRegistry
from miniharness.extensions.cordis_inspect import CordisInspectError
from miniharness.extensions.plugin_runtime import install_plugin_runtime
from miniharness.llm.fake import FakeLlmAdapter

_REPO = Path(__file__).resolve().parents[1]
_HELLO = _REPO / "examples" / "plugins" / "hello-bundle"


class ToolCordisTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.abspath(self._tmp.name)
        config_file = os.path.join(self.home, "cordis.yml")
        with open(config_file, "w", encoding="utf-8") as handle:
            handle.write("plugins: []\n")
        self.ctx, _ = boot(config_file)
        self.addCleanup(self.ctx.dispose)
        install_sessions(self.ctx)
        install_agents(self.ctx)
        profile_dir = resolve_profile_dir("web", self.home)
        init_profile(profile_dir, [])
        patch_path = os.path.join(profile_dir, PROFILE_PATCH_FILENAME)
        editor = install_config_editor(
            self.ctx, profile_dir=profile_dir, patch_path=patch_path, home=self.home)
        self.manager = install_plugin_manager(self.ctx, editor)
        install_plugin_runtime(self.ctx, allow_define=False)
        self.reg = ToolRegistry(self.ctx)
        self.agent = AgentLoop(
            Session("sess-tool-cordis"),
            FakeLlmAdapter(final_text="ok"),
            self.reg,
            self.ctx,
            system_prompt="test",
        )
        self.agent.publish()
        self.exec = ToolExec(agent=self.agent)

    def _tool(self, name: str):
        tool = self.reg.resolve(name, self.agent.ctx)
        self.assertIsNotNone(tool, name)
        return tool

    def _install_hello(self):
        spec = f"path:{_HELLO.resolve()}"
        outcome = self.manager.install_bundle(
            spec, {"expected": {"name": "hello-bundle", "version": "1.0.0"}})
        self.assertEqual(outcome["application"], "applied", outcome)

    def test_tools_registered_on_agent(self):
        names = [
            "cordis_inspect",
            "cordis_inspect_list",
            "cordis_run",
            "cordis_stop",
        ]
        for name in names:
            self.assertIsNotNone(self.reg.resolve(name, self.agent.ctx), name)

    def test_cordis_inspect_lists_host_providers(self):
        tool = self._tool("cordis_inspect")
        value = tool.execute({}, self.exec)
        providers = value["providers"]
        ids = {row["id"] for row in providers}
        self.assertIn("PluginRuntime", ids)
        self.assertIn("Runtime", ids)

    def test_cordis_inspect_query_inventory(self):
        self._install_hello()
        tool = self._tool("cordis_inspect")
        value = tool.execute({
            "query": {
                "platform": "host",
                "provider": "PluginRuntime",
                "method": "inventory",
            },
        }, self.exec)
        rows = value["data"]["rows"]
        self.assertTrue(any(row["pluginId"] == "hello-bundle" for row in rows))

    def test_cordis_run_and_stop_via_tools(self):
        self._install_hello()
        run_tool = self._tool("cordis_run")
        activated = run_tool.execute({"pluginId": "hello-bundle"}, self.exec)
        self.assertIn("runId", activated)
        stop_tool = self._tool("cordis_stop")
        stopped = stop_tool.execute({"pluginId": "hello-bundle"}, self.exec)
        self.assertEqual(stopped["status"], "stopped")

    def test_client_inspect_query_fails(self):
        inspect = self.ctx.get("cordisInspect")
        with self.assertRaises(CordisInspectError) as raised:
            inspect.query("client", "Tool", "listTools", None, self.agent, None)
        self.assertEqual(raised.exception.code, "INSPECT_CLIENT_UNAVAILABLE")

    def test_render_is_json_text(self):
        tool = self._tool("cordis_inspect_list")
        value = tool.execute({}, self.exec)
        text = tool.render({}, value)
        parsed = json.loads(text)
        self.assertIn("providers", parsed)


if __name__ == "__main__":
    unittest.main()