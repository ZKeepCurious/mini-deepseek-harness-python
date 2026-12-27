"""仓库随附 workflow 教程脚本：前台一次 run + durable 记录。"""
import asyncio
import tempfile
import unittest
from pathlib import Path

from miniharness.core.session.persistence import JsonlPersistence
from miniharness.core.session_store import install_sessions
from miniharness.core.tools import ToolExec
from miniharness.jobs import install_jobs
from miniharness.ptc_runtime import install_ptc_runtime
from miniharness.seams.subagent.continuation import SubagentContinuationManager
from miniharness.tool_workflow import create_workflow_tool
from miniharness.workflow_ptc import install_workflow_engine

from tests.test_continuation import _parent_loop

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = _REPO_ROOT / "examples" / "workflow" / "scripts" / "minimal_foreground.wf.py"


class WorkflowExamplesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.parent, self.ctx, self.reg = _parent_loop(session_id="wf-tutorial")
        install_sessions(self.ctx)
        install_jobs(self.ctx)
        persistence = JsonlPersistence(self._tmp.name)
        self.manager = SubagentContinuationManager(self.parent, persistence)
        install_ptc_runtime(self.ctx)
        self.ctx.provide("subagents", self.manager)
        install_workflow_engine(self.ctx, {"provider": "spawn"})
        self.tool = create_workflow_tool(self.ctx)
        self.reg.register(self.tool)
        self.addCleanup(self.ctx.dispose)

    def test_example_script_file_exists(self):
        self.assertTrue(_SCRIPT.is_file(), _SCRIPT)

    def test_minimal_foreground_from_examples_tree(self):
        script = _SCRIPT.read_text(encoding="utf-8")
        self.assertIn("tutorial-minimal", script)
        exec_ = ToolExec(agent=self.parent, parent=None)
        value = asyncio.run(self.tool.execute({
            "script": script,
            "meta": {"name": "tutorial-minimal", "description": "examples/workflow"},
        }, exec_))
        self.assertEqual(value["kind"], "foreground")
        self.assertEqual(value["result"]["label"], "tutorial-minimal")
        types = [
            event["type"] for event in self.parent.session.events
            if event["type"].startswith("tool-workflow/")
        ]
        self.assertEqual(types, ["tool-workflow/run-start", "tool-workflow/run-end"])


if __name__ == "__main__":
    unittest.main()