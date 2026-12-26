import json
import os
import tempfile
import unittest

from miniharness.core.agents import install_agents
from miniharness.core.scope import Context
from miniharness.core.session_store import install_sessions
from miniharness.schedule import install_schedule
from miniharness.storage import install_storage
from miniharness.workspace import install_workspaces


class ScheduleWorkspaceTargetsTests(unittest.IsolatedAsyncioTestCase):
    async def test_adopt_on_domain_open(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = os.path.join(tmp, "storages")
            mini_home = os.path.join(tmp, "mini")
            os.makedirs(storage)
            os.makedirs(mini_home)
            project = os.path.abspath(os.path.join(tmp, "repo"))
            os.makedirs(project)
            with open(os.path.join(mini_home, "workspaces.json"), "w", encoding="utf-8") as handle:
                json.dump({
                    "workspaces": [{
                        "id": "ws",
                        "title": "Repo",
                        "path": project,
                        "sessionIds": [],
                        "createdAt": "2020-01-01T00:00:00.000Z",
                        "updatedAt": "2020-01-01T00:00:00.000Z",
                    }],
                    "order": ["ws"],
                    "archivedSessionIds": [],
                    "pinnedSessionIds": [],
                }, handle)
            with open(os.path.join(storage, "schedule.json"), "w", encoding="utf-8") as handle:
                json.dump({
                    "unit": {"name": "schedule", "version": 3},
                    "tables": {
                        "tasks": {
                            "task-1": {
                                "target": {
                                    "kind": "new_once",
                                    "sessionId": "sess-reserved",
                                    "create": {"cwd": project},
                                },
                                "record": {
                                    "id": "task-1",
                                    "kind": "at",
                                    "title": "T",
                                    "prompt": "ping",
                                    "scheduledAt": "2035-06-01T12:00:00.000Z",
                                },
                            },
                        },
                    },
                }, handle)
            ctx = Context(name="adopt-test")
            try:
                install_sessions(ctx)
                install_agents(ctx)
                ctx.on("session/flush", lambda _payload: None)
                install_storage(ctx, storage)
                install_workspaces(ctx, root=mini_home, storage_root=storage)
                service = install_schedule(ctx)
                await service._ensure_domain()
                task = service._table.get("task-1")
                self.assertIsNotNone(task)
                create = task["target"]["create"]
                self.assertEqual(create["destination"], {
                    "kind": "workspace",
                    "workspaceId": "ws",
                })
            finally:
                ctx.dispose()


if __name__ == "__main__":
    unittest.main()