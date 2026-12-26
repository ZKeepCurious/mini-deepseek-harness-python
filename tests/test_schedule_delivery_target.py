import asyncio
import os
import tempfile
import time
import unittest

from miniharness.core.agent_loop.agent import AgentLoop
from miniharness.core.agents import install_agents
from miniharness.core.scope import Context
from miniharness.core.session_store import install_sessions
from miniharness.core.tools import ToolRegistry
from miniharness.llm import FakeLlmAdapter
from miniharness.schedule import create_after_schedule_record, install_schedule
from miniharness.schedule.domain import _format_epoch_ms
from miniharness.storage import install_storage
from miniharness.workspace import install_workspaces


def _ms_local() -> int:
    return int(time.time() * 1000)


def _iso(epoch: int) -> str:
    return _format_epoch_ms(epoch)


def _past(record: dict, seconds_ago: int = 5) -> dict:
    now = _ms_local()
    return {**record, "scheduledAt": _iso(now - seconds_ago * 1000)}


class ScheduleNewTargetDeliveryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._home = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self._home.cleanup)
        self.project = os.path.join(self._tmp.name, "proj")
        os.makedirs(self.project)
        self.ctx = Context(name="schedule-new-target")
        self.addCleanup(self.ctx.dispose)
        install_sessions(self.ctx)
        install_agents(self.ctx)
        self.ctx.on("session/flush", lambda _payload: True)
        install_storage(self.ctx, os.path.join(self._tmp.name, "storage"))
        install_workspaces(self.ctx, root=self._home.name)
        self.tools = ToolRegistry(self.ctx)
        from miniharness.core.session import Session

        self.root_agent = AgentLoop(
            Session("root"),
            FakeLlmAdapter(final_text="ok"),
            self.tools,
            self.ctx,
        )
        self.root_agent.publish()
        self.service = install_schedule(self.ctx)

    async def _await_drive(self):
        while True:
            running = self.service._runtime._running
            if running is None:
                return
            await asyncio.shield(running)

    def test_new_target_delivers_to_created_session(self):
        async def run():
            await self.service._ensure_domain()
            workspaces = self.ctx.get("workspaces")
            workspace = workspaces.create_now(self.project)
            record = _past(create_after_schedule_record(
                "schedule-test-new", "hello", 60, _ms_local(), "T"))
            await self.service._table.put("schedule-test-new", {
                "sessionId": "root",
                "record": record,
                "status": "active",
                "target": {
                    "kind": "new",
                    "create": {
                        "destination": {
                            "kind": "workspace",
                            "workspaceId": workspace.id,
                        },
                    },
                },
                "deliveryHistory": {
                    "records": [],
                    "earlierRecordsUnavailable": False,
                },
            })
            self.service._runtime.request_drive()
            await self._await_drive()
            row = self.service._table.get("schedule-test-new")
            self.assertEqual(row["status"], "inactive")
            pending = row.get("pendingDelivery")
            self.assertIsInstance(pending, dict)
            session_id = pending["targetSessionId"]
            self.assertIn(session_id, workspace.sessionIds)
            agents = self.ctx.get("agents")
            self.assertIsNotNone(agents.get(session_id))
            history = row["deliveryHistory"]["records"]
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0].get("targetSessionId"), session_id)
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()