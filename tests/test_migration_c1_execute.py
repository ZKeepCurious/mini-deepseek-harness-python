import json
import os
import tempfile
import unittest

from miniharness.migration import (
    C1MigrationError,
    build_workspace_unit_v3_from_mini_registry,
    commit_c1_migration,
    prepare_c1_migration,
)


class MigrationC1ExecuteTests(unittest.TestCase):
    def test_prepare_and_commit_roundtrip(self) -> None:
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
                        "sessionIds": ["s1"],
                        "createdAt": "2020-01-01T00:00:00.000Z",
                        "updatedAt": "2020-01-02T00:00:00.000Z",
                    }],
                    "order": ["ws1"],
                    "archivedSessionIds": [],
                    "pinnedSessionIds": [],
                    "defaultWorkspaceId": "ws1",
                }, handle)
            sched_path = os.path.join(storage, "schedule.json")
            with open(sched_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "unit": {"name": "schedule", "version": 1},
                    "tables": {
                        "tasks": {
                            "task-a": {
                                "sessionId": "sess-x",
                                "record": {
                                    "id": "task-a",
                                    "kind": "at",
                                    "title": "T",
                                    "prompt": "hi",
                                    "scheduledAt": "2030-01-01T00:00:00.000Z",
                                },
                            },
                            "task-b": {
                                "target": {
                                    "kind": "new_once",
                                    "create": {"cwd": project},
                                },
                                "record": {
                                    "id": "task-b",
                                    "kind": "at",
                                    "title": "U",
                                    "prompt": "go",
                                    "scheduledAt": "2030-02-01T00:00:00.000Z",
                                },
                            },
                        },
                    },
                }, handle)

            prepared = prepare_c1_migration(
                mini_harness_root=mini_root,
                storage_root=storage,
            )
            self.assertTrue(os.path.isfile(prepared.workspace_candidate))
            with open(prepared.workspace_candidate, encoding="utf-8") as handle:
                workspace_unit = json.load(handle)
            self.assertEqual(workspace_unit["unit"]["version"], 3)
            env_id = workspace_unit["tables"]["workspaces"]["ws1"]["defaultEnvironmentId"]
            self.assertEqual(
                workspace_unit["tables"]["environments"][env_id]["resources"][0]["path"],
                project,
            )

            with open(prepared.schedule_candidate, encoding="utf-8") as handle:
                schedule_unit = json.load(handle)
            self.assertEqual(schedule_unit["unit"]["version"], 3)
            adopted = schedule_unit["tables"]["tasks"]["task-b"]["target"]["create"]
            self.assertEqual(adopted["destination"], {
                "kind": "workspace",
                "workspaceId": "ws1",
            })

            outcome = commit_c1_migration(storage_root=storage)
            self.assertEqual(outcome["phase"], "committed")
            self.assertTrue(os.path.isfile(os.path.join(storage, "workspace.json")))
            live_sched_path = os.path.join(storage, "schedule.json")
            with open(live_sched_path, encoding="utf-8") as handle:
                live_sched = json.load(handle)
            self.assertEqual(live_sched["unit"]["version"], 3)
            self.assertFalse(os.path.isfile(registry_path))
            self.assertTrue(os.path.isfile(registry_path + ".pre-c1"))

            with self.assertRaises(C1MigrationError):
                commit_c1_migration(storage_root=storage)

    def test_prepare_blocks_on_precheck_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mini_root = os.path.join(tmp, "mini")
            storage = os.path.join(tmp, "storages")
            os.makedirs(mini_root)
            os.makedirs(storage)
            registry_path = os.path.join(mini_root, "workspaces.json")
            with open(registry_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "workspaces": [
                        {
                            "id": "a",
                            "title": "A",
                            "path": os.path.abspath(os.path.join(tmp, "a")),
                            "sessionIds": ["dup"],
                        },
                        {
                            "id": "b",
                            "title": "B",
                            "path": os.path.abspath(os.path.join(tmp, "b")),
                            "sessionIds": ["dup"],
                        },
                    ],
                    "order": ["a", "b"],
                    "archivedSessionIds": [],
                    "pinnedSessionIds": [],
                }, handle)
            with self.assertRaises(C1MigrationError):
                prepare_c1_migration(mini_harness_root=mini_root, storage_root=storage)

    def test_build_workspace_unit_preserves_order(self) -> None:
        doc = build_workspace_unit_v3_from_mini_registry({
            "workspaces": [
                {
                    "id": "second",
                    "title": "S",
                    "path": "/tmp/s",
                    "sessionIds": [],
                    "createdAt": "2020-01-01T00:00:00.000Z",
                },
                {
                    "id": "first",
                    "title": "F",
                    "path": "/tmp/f",
                    "sessionIds": [],
                    "createdAt": "2020-01-01T00:00:00.000Z",
                },
            ],
            "order": ["first", "second"],
            "archivedSessionIds": [],
            "pinnedSessionIds": [],
        })
        self.assertEqual(doc["global"]["workspaceIds"], ["first", "second"])


if __name__ == "__main__":
    unittest.main()