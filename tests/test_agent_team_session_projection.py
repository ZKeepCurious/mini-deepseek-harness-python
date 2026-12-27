"""agentTeam 会话投影与 setEnabled（批 A web 任务板）。"""
import tempfile
import unittest

from miniharness.core.agents import install_agents
from miniharness.core.scope import Context
from miniharness.core.session import Session
from miniharness.core.session_store import install_sessions
from miniharness.core.tools import ToolRegistry
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.seams.agent_team import build_team_service
from miniharness.seams.agent_team.session_projection import (
    TeamProjectionState,
    apply_agent_team_projection,
    team_projection_wire_view,
)
from miniharness.seams.agent_team.types import TeamTaskSnapshot
from miniharness.seams.subagent.continuation import SubagentContinuationManager
from miniharness.core.agent_loop.agent import AgentLoop
from miniharness.core.session.persistence import JsonlPersistence
class AgentTeamSessionProjectionTest(unittest.TestCase):
    def test_mode_and_task_wire_view(self):
        state = apply_agent_team_projection(
            TeamProjectionState(id="root"),
            {"type": "team/mode", "seq": 1, "data": {"enabled": True}},
        )
        task = TeamTaskSnapshot(
            id="task-1",
            revision=1,
            subject="alpha",
            description="do",
            status="pending",
        )
        state = apply_agent_team_projection(
            state,
            {
                "type": "team/task",
                "seq": 2,
                "data": {"version": 2, "teamId": "root", "task": task.to_dict()},
            },
        )
        wire = team_projection_wire_view(state)
        self.assertTrue(wire["enabled"])
        self.assertEqual(len(wire["tasks"]), 1)
        self.assertEqual(wire["tasks"][0]["subject"], "alpha")

    def test_set_enabled_appends_team_mode(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        persistence = JsonlPersistence(tmp.name)
        ctx = Context()
        install_sessions(ctx)
        install_agents(ctx)
        ctx.provide("sessionPersistence", persistence)
        reg = ToolRegistry(ctx)
        root = AgentLoop(Session("root"), FakeLlmAdapter(final_text="ok"), reg, ctx)
        root.publish()
        mgr = SubagentContinuationManager(root, persistence)
        svc = build_team_service(ctx, mgr)
        self.assertFalse(svc.is_enabled(root))
        svc.set_enabled(root, True)
        self.assertTrue(svc.is_enabled(root))
        events = [e for e in root.session.own_events() if e.get("type") == "team/mode"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["data"]["enabled"], True)

if __name__ == "__main__":
    unittest.main()