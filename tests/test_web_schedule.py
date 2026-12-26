"""040：schedule Host Remote（`web/api.py`）验收。"""
import asyncio
import os
import tempfile
import unittest

from miniharness.core.agents import install_agents
from miniharness.core.scope import Context
from miniharness.core.session_store import install_sessions
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.schedule import install_schedule
from miniharness.storage import install_storage
from miniharness.web.api import WebApi


class ScheduleWireTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="sched-wire")
        self.addCleanup(self.ctx.dispose)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        install_agents(self.ctx)
        install_sessions(self.ctx)
        install_storage(self.ctx, os.path.join(self.tmp.name, "storage"))
        self.service = install_schedule(self.ctx)
        self.api = WebApi(self.ctx, FakeLlmAdapter())
        self.session_id = self._value(self.api.dispatch(
            "session/create", "r0", {"cwd": os.path.join(self.tmp.name, "work")}))["sessionId"]

    def _value(self, response):
        self.assertTrue(response["result"]["ok"], response["result"].get("error"))
        return response["result"]["value"]

    def _error(self, response):
        self.assertFalse(response["result"]["ok"])
        return response["result"]["error"]

    def _create_task(self):
        entry = self._value(self.api.dispatch("schedule/create", "c0", {
            "title": "remind me",
            "prompt": "remind me",
            "timing": {"kind": "after", "after_seconds": 120},
            "target": {"kind": "session", "sessionId": self.session_id},
        }))
        return entry["id"]

    def _session_items(self, page: dict) -> list:
        items = page.get("items", page) if isinstance(page, dict) else page
        return [
            row for row in items
            if row.get("sessionId") == self.session_id
            or self.session_id in (row.get("involvedSessionIds") or [])
        ]

    def test_list_empty(self):
        page = self._value(self.api.dispatch("schedule/list", "s1", {"active": True}))
        self.assertEqual(self._session_items(page), [])

    def test_catalog_and_list_after_create(self):
        task_id = self._create_task()
        page = self._value(self.api.dispatch("schedule/list", "s2", {"active": True}))
        listed = self._session_items(page)
        self.assertEqual([row["id"] for row in listed], [task_id])
        catalog = self._value(self.api.dispatch("schedule/catalog", "s3", {}))
        entry = next(row for row in catalog if row["id"] == task_id)
        self.assertEqual(entry["sessionId"], self.session_id)
        self.assertEqual(entry["status"], "active")

    def test_edit_delete_unknown(self):
        result = self._value(self.api.dispatch("schedule/edit", "s4", {
            "id": "ghost",
            "action": "delete",
        }))
        self.assertEqual(result, {"id": "ghost", "code": "schedule_not_found"})

    def test_edit_delete_removes_task(self):
        task_id = self._create_task()
        view = self._value(self.api.dispatch(
            "schedule/view", "v1", {"id": task_id}))
        result = self._value(self.api.dispatch("schedule/edit", "s5", {
            "id": task_id,
            "action": "delete",
            "expectedUpdatedAt": view.get("updatedAt"),
        }))
        self.assertEqual(result, {"id": task_id, "deleted": True})
        page = self._value(self.api.dispatch("schedule/list", "s6", {"active": True}))
        self.assertEqual(self._session_items(page), [])

    def test_history_unknown_task(self):
        result = self._value(self.api.dispatch(
            "schedule/history", "s7", {"id": "ghost", "limit": 10}))
        self.assertEqual(result, {"id": "ghost", "code": "schedule_not_found"})

    def test_list_page_shape_and_edit_update(self):
        task_id = self._create_task()
        page = self._value(self.api.dispatch(
            "schedule/list", "p0", {"active": True, "limit": 1, "offset": 0}))
        self.assertEqual(page["limit"], 1)
        self.assertEqual(page["offset"], 0)
        self.assertGreaterEqual(page["total"], 1)
        self.assertEqual(page["shown"], 1)
        view = self._value(self.api.dispatch("schedule/view", "vu", {"id": task_id}))
        edited = self._value(self.api.dispatch("schedule/edit", "eu", {
            "id": task_id,
            "action": "update",
            "expectedUpdatedAt": view.get("updatedAt"),
            "patch": {"title": "renamed"},
        }))
        self.assertEqual(edited["id"], task_id)
        self.assertNotIn("code", edited)
        self.assertEqual(edited["title"], "renamed")

    def test_run_unknown_and_delete_inactive(self):
        missing = self._value(self.api.dispatch("schedule/run", "rn", {"id": "ghost"}))
        self.assertEqual(missing, {"id": "ghost", "code": "schedule_not_found"})
        result = self._value(self.api.dispatch("schedule/deleteInactive", "di", {}))
        self.assertIn("deleted", result)
        self.assertIsInstance(result["deleted"], int)

    def test_delivery_limits_and_create_view(self):
        limits = self._value(self.api.dispatch("schedule/deliveryLimits", "dl", {}))
        self.assertIn("newSessionIntervalSeconds", limits)
        task_id = self._create_task()
        view = self._value(self.api.dispatch("schedule/view", "v2", {"id": task_id}))
        self.assertEqual(view["id"], task_id)

    def test_schedule_changed_forwarded_on_events(self):
        async def go():
            gen = self.api.gateway.open_stream("$events", {"args": {}})
            await asyncio.wait_for(gen.__anext__(), timeout=2.0)
            await self.service.host_create({
                "title": "e",
                "prompt": "e",
                "timing": {"kind": "after", "after_seconds": 120},
                "target": {"kind": "session", "sessionId": self.session_id},
            })
            frames = []
            try:
                while True:
                    frame = await asyncio.wait_for(gen.__anext__(), timeout=2.0)
                    frames.append(frame)
                    if frame.get("event") == "schedule/changed":
                        break
            finally:
                await gen.aclose()
            return frames

        frames = asyncio.run(go())
        self.assertTrue(any(frame.get("event") == "schedule/changed" for frame in frames))

    def test_schedule_not_mounted(self):
        ctx2 = Context(name="bare-sched")
        try:
            api = WebApi(ctx2, FakeLlmAdapter())
            error = self._error(api.dispatch("schedule/list", "s8", {}))
            self.assertEqual(error["code"], "gateway/invocation-unavailable")
        finally:
            ctx2.dispose()


if __name__ == "__main__":
    unittest.main()