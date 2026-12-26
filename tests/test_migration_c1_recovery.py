import json
import os
import tempfile
import unittest

from miniharness.core.agents import install_agents
from miniharness.core.scope import Context
from miniharness.core.session_store import install_sessions
from miniharness.migration import commit_c1_migration, prepare_c1_migration
from miniharness.schedule import install_schedule
from miniharness.storage import install_storage
from miniharness.workspace import WorkspaceService, install_workspaces


class MigrationC1RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_committed_state_reloads_in_host(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mini_root = os.path.join(tmp, "mini")
            storage = os.path.join(tmp, "storages")
            os.makedirs(mini_root)
            os.makedirs(storage)
            project = os.path.abspath(os.path.join(tmp, "repo"))
            os.makedirs(project)
            registry_path = os.path.join(mini_root, "workspaces.json")
            with open(registry_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "workspaces": [{
                        "id": "ws1",
                        "title": "Repo",
                        "path": project,
                        "sessionIds": [],
                        "createdAt": "2020-01-01T00:00:00.000Z",
                        "updatedAt": "2020-01-01T00:00:00.000Z",
                    }],
                    "order": ["ws1"],
                    "archivedSessionIds": [],
                    "pinnedSessionIds": [],
                }, handle)
            with open(os.path.join(storage, "schedule.json"), "w", encoding="utf-8") as handle:
                json.dump({
                    "unit": {"name": "schedule", "version": 1},
                    "tables": {
                        "tasks": {
                            "t1": {
                                "sessionId": "s-main",
                                "record": {
                                    "id": "t1",
                                    "kind": "at",
                                    "title": "R",
                                    "prompt": "go",
                                    "scheduledAt": "2031-01-01T00:00:00.000Z",
                                },
                            },
                        },
                    },
                }, handle)
            prepare_c1_migration(mini_harness_root=mini_root, storage_root=storage)
            commit_c1_migration(storage_root=storage)
            self.assertFalse(os.path.isfile(registry_path))

            ctx = Context(name="recovery")
            try:
                install_sessions(ctx)
                install_agents(ctx)
                ctx.on("session/flush", lambda _payload: None)
                install_storage(ctx, storage)
                workspaces = install_workspaces(ctx, root=mini_root, storage_root=storage)
                self.assertEqual(len(workspaces.list()), 1)
                self.assertEqual(workspaces.list()[0].path, project)
                schedule = install_schedule(ctx)
                await schedule._ensure_domain()
                self.assertEqual(schedule._table.get("t1")["sessionId"], "s-main")
            finally:
                ctx.dispose()

            ctx2 = Context(name="reload")
            try:
                reloaded = WorkspaceService(ctx2, root=mini_root, storage_root=storage)
                self.assertEqual(reloaded.list()[0].defaultEnvironmentId,
                                 f"ws1-env")
            finally:
                ctx2.dispose()


if __name__ == "__main__":
    unittest.main()