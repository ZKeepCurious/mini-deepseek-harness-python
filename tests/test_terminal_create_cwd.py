"""terminal/create 可选 cwd：多目录环境根内择一起始目录。"""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from miniharness.core.agent_loop.resident_loop import run_on_resident
from miniharness.core.scope import Context
from miniharness.core.session_store import SessionStore
from miniharness.seams.sandbox_policy import SandboxPolicyService
from miniharness.terminal_controller.index import install_terminal_controller
from miniharness.workspace import install_workspaces
from miniharness.workspace_controller import install_workspace_controller


class TestTerminalCreateCwd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.primary = os.path.join(self._tmp.name, "main")
        self.extra = os.path.join(self._tmp.name, "side")
        os.makedirs(self.primary)
        os.makedirs(self.extra)
        self.ctx = Context(name="terminal-cwd-test")
        self.addCleanup(self.ctx.dispose)
        SandboxPolicyService(self.ctx, {"mode": "danger-full-access"})
        self.store = SessionStore(self.ctx)
        install_workspaces(self.ctx, root=os.path.join(self._tmp.name, "home"))
        install_workspace_controller(self.ctx)
        self.spawned: list[dict] = []

        def fake_spawn(spec):
            self.spawned.append(spec)
            return MagicMock(output=MagicMock(subscribe=lambda *args: None))

        shell = {"path": "/bin/sh", "name": "sh", "args": []}
        self.controller = install_terminal_controller(
            self.ctx,
            spawn_terminal=fake_spawn,
            resolve_shell_fn=lambda *args, **kwargs: shell,
            discover_shells_fn=lambda *args, **kwargs: [shell],
        )
        self.session_id = "sess-terminal-cwd"
        workspace_controller = self.ctx.get("workspaceController")
        created = workspace_controller.create({"path": self.primary})["workspace"]
        workspace_id = created["workspaceId"]
        env_id = created["defaultEnvironmentId"]
        self.store.create(self.session_id, {"meta": {"cwd": self.primary}})
        workspace = self.ctx.get("workspaces").get(workspace_id)
        run_on_resident(workspace.attach_session(self.session_id))
        workspace_controller.update_environment({
            "environmentId": env_id,
            "resources": [
                {"kind": "dir", "path": self.primary},
                {"kind": "dir", "path": self.extra},
            ],
        })
        self.agent = SimpleNamespace(
            id=self.session_id,
            session=SimpleNamespace(session_id=self.session_id, meta={"cwd": self.primary}),
        )

    def test_resolve_spawn_cwd_defaults_to_working_directory(self):
        cwd = self.controller._resolve_spawn_cwd(self.agent, {}, self.primary)
        self.assertEqual(cwd, self.primary)

    def test_resolve_spawn_cwd_accepts_environment_root(self):
        cwd = self.controller._resolve_spawn_cwd(
            self.agent, {"cwd": self.extra}, self.primary)
        self.assertEqual(cwd, os.path.realpath(self.extra))

    def test_resolve_spawn_cwd_rejects_outside_environment_roots(self):
        outside = os.path.join(self._tmp.name, "outside")
        os.makedirs(outside)
        with self.assertRaisesRegex(RuntimeError, "outside the workspace environment"):
            self.controller._resolve_spawn_cwd(self.agent, {"cwd": outside}, self.primary)

    @patch("miniharness.terminal_controller.index.BrowserTerminal")
    def test_create_passes_explicit_cwd_to_spawn(self, browser_terminal):
        info = {"id": "t1", "title": "sh", "shell": {}, "cwd": "", "cols": 80, "rows": 24,
                "state": "running", "exitCode": None}
        browser_terminal.return_value = MagicMock(info=info)
        request = {"id": "t1", "cols": 80, "rows": 24, "cwd": self.extra}
        self.controller.create(self.agent, request)
        self.assertEqual(len(self.spawned), 1)
        self.assertEqual(self.spawned[0]["cwd"], os.path.realpath(self.extra))


if __name__ == "__main__":
    unittest.main()