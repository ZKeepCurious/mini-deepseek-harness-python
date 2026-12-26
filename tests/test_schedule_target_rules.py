import asyncio
import os
import tempfile
import time
import unittest

from miniharness.core.agent_loop.factory import install_agent_loop_factory
from miniharness.core.agents import install_agents
from miniharness.core.scope import Context
from miniharness.core.session_store import install_sessions
from miniharness.core.tools import ToolRegistry
from miniharness.llm import FakeLlmAdapter
from miniharness.schedule import create_after_schedule_record, install_schedule
from miniharness.schedule.delivery_target import ScheduleDeliveryError
from miniharness.schedule.domain import ScheduleInputError, _format_epoch_ms
from miniharness.schedule.storage import _validate_create_spec
from miniharness.storage import install_storage
from miniharness.workspace import install_workspaces


def _ms_local() -> int:
    return int(time.time() * 1000)


def _iso(epoch: int) -> str:
    return _format_epoch_ms(epoch)


def _past(record: dict, seconds_ago: int = 5) -> dict:
    now = _ms_local()
    return {**record, "scheduledAt": _iso(now - seconds_ago * 1000)}


class ScheduleTargetRulesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._home = tempfile.TemporaryDirectory()
        self.project = os.path.join(self._tmp.name, "proj")
        os.makedirs(self.project)
        self.ctx = Context(name="schedule-target-rules")
        install_sessions(self.ctx)
        install_agents(self.ctx)
        self.ctx.on("session/flush", lambda _payload: True)
        install_storage(self.ctx, os.path.join(self._tmp.name, "storage"))
        install_workspaces(self.ctx, root=self._home.name)
        tools = ToolRegistry(self.ctx)
        install_agent_loop_factory(self.ctx, FakeLlmAdapter(final_text="ok"), tools)
        self.ctx.get("agents").create({"sessionId": "root"})
        self.service = install_schedule(self.ctx)
        self.workspace = self.ctx.get("workspaces").create_now(self.project)

    async def asyncTearDown(self) -> None:
        self.ctx.dispose()
        self._tmp.cleanup()
        self._home.cleanup()

    def test_storage_rejects_destination_and_cwd(self) -> None:
        with self.assertRaises(ValueError):
            _validate_create_spec({
                "destination": {"kind": "workspace", "workspaceId": "w"},
                "cwd": self.project,
            })

    async def test_create_rejects_unknown_workspace(self) -> None:
        await self.service._ensure_domain()
        with self.assertRaises(ScheduleInputError) as caught:
            await self.service.create("root", {
                "prompt": "p", "title": "t", "after_seconds": 3600,
                "target": {
                    "kind": "new",
                    "create": {
                        "destination": {"kind": "workspace", "workspaceId": "missing"},
                    },
                },
            })
        self.assertEqual(caught.exception.code, "invalid_rule")

    async def test_delivery_keeps_task_when_workspace_deleted(self) -> None:
        await self.service._ensure_domain()
        workspace_id = self.workspace.id
        record = _past(create_after_schedule_record(
            "task-gone-ws", "hello", 60, _ms_local(), "T"))
        await self.service._table.put("task-gone-ws", {
            "sessionId": "root",
            "record": record,
            "status": "active",
            "target": {
                "kind": "new",
                "create": {
                    "destination": {"kind": "workspace", "workspaceId": workspace_id},
                },
            },
            "deliveryHistory": {"records": [], "earlierRecordsUnavailable": False},
        })
        self.ctx.get("workspaces").delete(workspace_id)
        self.service._runtime.request_drive()
        while self.service._runtime._running is not None:
            await asyncio.shield(self.service._runtime._running)
        row = self.service._table.get("task-gone-ws")
        self.assertEqual(row["status"], "active")
        self.assertEqual(len(row["deliveryHistory"]["records"]), 0)

    async def test_resolve_delivery_raises_workspace_not_found(self) -> None:
        from miniharness.schedule.delivery_target import resolve_delivery_target

        await self.service._ensure_domain()
        task = {
            "sessionId": "root",
            "record": create_after_schedule_record("x", "p", 60, _ms_local(), "t"),
            "target": {
                "kind": "new",
                "create": {
                    "destination": {"kind": "workspace", "workspaceId": "nope"},
                },
            },
        }
        with self.assertRaises(ScheduleDeliveryError) as caught:
            await resolve_delivery_target(
                self.ctx, task,
                commit=self.service._commit_task,
                resolve_agent=self.service._resolve_agent,
            )
        self.assertEqual(caught.exception.code, "workspace/not-found")


if __name__ == "__main__":
    unittest.main()