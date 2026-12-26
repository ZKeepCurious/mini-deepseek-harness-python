import json
import os
import tempfile
import unittest

from miniharness.migration import backup_manifest, run_c1_precheck


class MigrationC1PrecheckTests(unittest.TestCase):
    def test_clean_mini_registry_and_empty_schedule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "mini")
            os.makedirs(root)
            ws_path = os.path.join(root, "workspaces.json")
            project = os.path.abspath(os.path.join(tmp, "proj"))
            os.makedirs(project)
            with open(ws_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "workspaces": [{
                        "id": "ws-1",
                        "title": "Main",
                        "path": project,
                        "sessionIds": ["sess-a"],
                    }],
                    "order": ["ws-1"],
                    "sessionIds": ["sess-a"],
                    "archivedSessionIds": [],
                    "pinnedSessionIds": [],
                    "defaultWorkspaceId": "ws-1",
                }, handle)
            storage = os.path.join(tmp, "storages")
            os.makedirs(storage)
            report = run_c1_precheck(
                mini_harness_root=root,
                storage_root=storage,
            )
            self.assertTrue(report.ok)
            self.assertEqual(report.workspace_layout, "mini-registry-v0")
            self.assertEqual(report.workspace_count, 1)
            manifest = backup_manifest(ws_path)
            self.assertEqual(len(manifest), 1)
            self.assertEqual(manifest[0]["path"], os.path.abspath(ws_path))

    def test_blocking_session_dual_workspace_ownership(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "mini")
            os.makedirs(root)
            ws_path = os.path.join(root, "workspaces.json")
            base = os.path.abspath(tmp)
            with open(ws_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "workspaces": [
                        {
                            "id": "w1",
                            "title": "A",
                            "path": os.path.join(base, "a"),
                            "sessionIds": ["shared"],
                        },
                        {
                            "id": "w2",
                            "title": "B",
                            "path": os.path.join(base, "b"),
                            "sessionIds": ["shared"],
                        },
                    ],
                    "order": ["w1", "w2"],
                    "sessionIds": ["shared"],
                    "archivedSessionIds": [],
                    "pinnedSessionIds": [],
                    "defaultWorkspaceId": "w1",
                }, handle)
            report = run_c1_precheck(mini_harness_root=root, storage_root=os.path.join(tmp, "s"))
            self.assertFalse(report.ok)
            codes = [issue.code for issue in report.issues]
            self.assertIn("session-multiple-owners", codes)

    def test_schedule_cwd_maps_to_workspace_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "mini")
            storage = os.path.join(tmp, "storages")
            os.makedirs(root)
            os.makedirs(storage)
            project = os.path.abspath(os.path.join(tmp, "repo"))
            os.makedirs(project)
            ws_path = os.path.join(root, "workspaces.json")
            with open(ws_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "workspaces": [{
                        "id": "ws",
                        "title": "Repo",
                        "path": project,
                        "sessionIds": [],
                    }],
                    "order": ["ws"],
                    "sessionIds": [],
                    "archivedSessionIds": [],
                    "pinnedSessionIds": [],
                    "defaultWorkspaceId": "ws",
                }, handle)
            sched_path = os.path.join(storage, "schedule.json")
            with open(sched_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "unit": {"version": 1, "name": "schedule"},
                    "tables": {
                        "tasks": {
                            "task-1": {
                                "target": {
                                    "kind": "new",
                                    "create": {"cwd": project},
                                },
                            },
                        },
                    },
                }, handle)
            report = run_c1_precheck(
                mini_harness_root=root,
                storage_root=storage,
            )
            self.assertTrue(report.ok)
            self.assertEqual(len(report.cwd_schedule_tasks), 1)
            self.assertEqual(report.cwd_schedule_tasks[0]["workspaceIds"], ["ws"])

    def test_schedule_cwd_unmapped_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "mini")
            storage = os.path.join(tmp, "storages")
            os.makedirs(root)
            os.makedirs(storage)
            sched_path = os.path.join(storage, "schedule.json")
            orphan = os.path.abspath(os.path.join(tmp, "orphan"))
            with open(sched_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "unit": {"version": 1},
                    "tables": {
                        "tasks": {
                            "t": {"target": {"kind": "new", "create": {"cwd": orphan}}},
                        },
                    },
                }, handle)
            report = run_c1_precheck(
                mini_harness_root=root,
                storage_root=storage,
            )
            self.assertFalse(report.ok)
            codes = [issue.code for issue in report.issues]
            self.assertIn("schedule-cwd-unmapped", codes)


if __name__ == "__main__":
    unittest.main()