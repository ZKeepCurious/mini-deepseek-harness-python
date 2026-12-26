import os
import shutil
import tempfile
import unittest

from miniharness.core.scope import Context
from miniharness.preset.presets import builtin_roster
from miniharness.ptc_runtime import (
    NodeTypeScriptPtcRuntime,
    PtcNodeUnavailable,
    PtcRuntimeConflict,
    PythonPtcRuntime,
    install_ptc_runtime,
)
from miniharness.ptc_runtime.types import PtcRunRequest


class PtcTrackInstallTest(unittest.TestCase):
    def test_default_install_is_python_track(self):
        ctx = Context(name="ptc-py")
        self.addCleanup(ctx.dispose)
        runtime = install_ptc_runtime(ctx)
        self.assertIsInstance(runtime, PythonPtcRuntime)
        self.assertEqual(runtime.language, "python")
        self.assertEqual(runtime.program_format, "function-body")
        self.assertFalse(runtime.retains_state)

    def test_typescript_track_fail_closed_without_node(self):
        ctx = Context(name="ptc-ts-missing")
        self.addCleanup(ctx.dispose)
        missing = os.path.join(tempfile.gettempdir(), "miniharness-no-such-node")
        with self.assertRaises(PtcNodeUnavailable) as raised:
            install_ptc_runtime(ctx, track="typescript", node_bin=missing)
        self.assertEqual(raised.exception.code, "PTC_NODE_UNAVAILABLE")
        self.assertIsNone(ctx.get("ptcRuntime"))

    def test_typescript_track_does_not_silently_install_python(self):
        ctx = Context(name="ptc-no-fallback")
        self.addCleanup(ctx.dispose)
        missing = os.path.join(tempfile.gettempdir(), "miniharness-no-such-node")
        with self.assertRaises(PtcNodeUnavailable):
            install_ptc_runtime(ctx, track="typescript", node_bin=missing)
        python = install_ptc_runtime(ctx, track="python")
        self.assertIsInstance(python, PythonPtcRuntime)


class NodeRuntimeContractTest(unittest.TestCase):
    def test_conflict_on_concurrent_owner(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node not on PATH")
        runtime = NodeTypeScriptPtcRuntime(node_bin=node)
        owner = object()
        runtime._inflight.add(id(owner))
        with self.assertRaises(PtcRuntimeConflict) as raised:
            import asyncio
            asyncio.run(runtime.run(runtime.resolve(PtcRunRequest(
                program="return 1", stateOwner=owner))))
        self.assertEqual(raised.exception.code, "PTC_RUNTIME_CONFLICT")

    def test_scoped_repl_return_when_node_present(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node not on PATH")
        runtime = NodeTypeScriptPtcRuntime(node_bin=node)
        self.assertEqual(runtime.language, "typescript")
        self.assertEqual(runtime.program_format, "scoped-repl")
        self.assertTrue(runtime.retains_state)
        import asyncio
        spec = runtime.resolve(PtcRunRequest(program="return 1 + 2"))
        result = asyncio.run(runtime.run(spec))
        self.assertIsNone(result.error)
        self.assertEqual(result.value, 3)


class PresetRosterTracksTest(unittest.TestCase):
    def test_shipped_presets_include_chat_and_ptc_tracks(self):
        roster = builtin_roster()
        ids = roster.ids()
        self.assertIn("standard", ids)
        self.assertIn("minimal", ids)
        self.assertIn("chat", ids)
        self.assertIn("ptc", ids)
        self.assertIn("ptc-python", ids)
        self.assertEqual(ids.index("standard"), 0)
        self.assertEqual(ids.index("minimal"), 1)
        self.assertEqual(roster.resolve("standard").toolRegistry, "native")
        self.assertEqual(roster.resolve("chat").toolRegistry, "native")
        self.assertEqual(roster.resolve("ptc").toolRegistry, "ptc")
        self.assertEqual(roster.resolve("ptc-python").toolRegistry, "ptc")
        self.assertEqual(roster.resolve("ptc").tools, ["run_code"])
        self.assertEqual(roster.resolve("chat").tools, ["web_search"])
