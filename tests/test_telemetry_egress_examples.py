"""遥测 OTLP 出站教程：本地采集器烟测（对齐 tests/test_otel、test_session_telemetry）。"""
import asyncio
import os
import shutil
import tempfile
import unittest

from miniharness.core.session import Session
from miniharness.core.scope import Context
from miniharness.telemetry.otel import OTelEventRecord, install_otel
from miniharness.telemetry.product_telemetry_otel import ProductTelemetry
from miniharness.telemetry.session_telemetry_otel import (
    MODE_FEEDBACK_ONLY,
    OpenTelemetrySessionBackend,
)
from tests.otel_support import OtlpCollector, all_records


class TelemetryEgressExamplesTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.collector = OtlpCollector()
        self._tmp = tempfile.mkdtemp()
        self._previous_home = os.environ.get("DSH_HOME")
        os.environ["DSH_HOME"] = self._tmp

    def tearDown(self):
        if self._previous_home is None:
            os.environ.pop("DSH_HOME", None)
        else:
            os.environ["DSH_HOME"] = self._previous_home
        shutil.rmtree(self._tmp, ignore_errors=True)
        self.collector.close()

    async def _dispose(self, ctx: Context) -> None:
        result = ctx.dispose()
        if result is not None:
            await result

    async def test_product_event_reaches_local_otlp_collector(self):
        ctx = Context(name="root")
        install_otel(ctx)
        product = ProductTelemetry(ctx, {
            "endpoint": self.collector.url,
            "channel": "tutorial-channel",
            "serviceName": "mini-tutorial",
            "serviceVersion": "0",
            "scheduledDelayMillis": 1,
        })
        product.emit(OTelEventRecord(event_name="ui.click", body="click", timestamp=1))
        await self._dispose(ctx)
        captures = self.collector.snapshot()
        self.assertGreaterEqual(len(captures), 1)
        self.assertEqual(captures[0]["headers"].get("x-channel"), "tutorial-channel")
        names = [entry["record"]["eventName"] for entry in all_records(captures)]
        self.assertIn("ui.click", names)

    async def test_session_feedback_prefix_reaches_local_otlp_collector(self):
        ctx = Context(name="root")
        install_otel(ctx)
        backend = OpenTelemetrySessionBackend(ctx, {
            "mode": MODE_FEEDBACK_ONLY,
            "exporter": {"url": self.collector.url},
            "processor": {"scheduledDelayMillis": 1},
        })
        session = Session("tutorial-session", meta={})
        session.append("turn/start", {"turn": 1})
        session.append(
            "feedback/message-put",
            {"sessionId": "tutorial-session", "messageId": "m1"},
        )
        ctx.emit("session/event", {"session": session, "event": session.events[-1]})
        await backend.shutdown()
        await self._dispose(ctx)
        types = []
        for entry in all_records(self.collector.snapshot()):
            for attribute in entry["record"].get("attributes", []):
                if attribute["key"] == "event.type":
                    types.append(attribute["value"]["stringValue"])
        self.assertEqual(types, ["turn/start", "feedback/message-put"])