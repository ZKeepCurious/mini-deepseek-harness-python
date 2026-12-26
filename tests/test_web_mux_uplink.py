"""remote.mux 上行流控（streamInboxBytes / gateway protocol）。"""

import asyncio
import contextlib
import json
import unittest

from miniharness.web.mux import RemoteStreamMuxConnection
from miniharness.web.uplink import UplinkInbox, UplinkViolation


class UplinkInboxTest(unittest.TestCase):
    def test_overflow_fail_closed(self):
        inbox = UplinkInbox(100, "terminal/attach")
        self.assertIsNone(inbox.push({"a": 1}, 60))
        violation = inbox.push({"b": 2}, 50)
        self.assertIsInstance(violation, UplinkViolation)
        self.assertEqual(violation.code, "gateway/uplink-overflow")
        self.assertEqual(violation.details, {"endpoint": "terminal/attach"})

    def test_item_after_end_is_protocol_error(self):
        inbox = UplinkInbox(1024, "terminal/attach")
        inbox.end()
        violation = inbox.push({"late": True}, 10)
        self.assertIsNotNone(violation)
        self.assertEqual(violation.code, "gateway/protocol")


class _FakeWebSocket:
    def __init__(self):
        self.incoming: asyncio.Queue = asyncio.Queue()
        self.sent: list[str] = []
        self._closed = False

    async def receive(self):
        if self._closed:
            return {"type": "websocket.disconnect"}
        return await self.incoming.get()

    async def send_text(self, text: str):
        if self._closed:
            raise RuntimeError("closed")
        self.sent.append(text)

    async def close(self, code=None):
        self._closed = True


class _HoldOpenGateway:
    def open_stream(self, endpoint, payload, uplink=None, uplink_window=None,
                    principal=None):
        async def hold():
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                return
            yield {"held": True}

        return hold()


class MuxUplinkFlowTest(unittest.IsolatedAsyncioTestCase):
    async def test_inbox_overflow_emits_stream_error(self):
        gateway = _HoldOpenGateway()
        ws = _FakeWebSocket()
        conn = RemoteStreamMuxConnection(
            gateway, ws, stream_inbox_bytes=200, stream_outbox_bytes=1_048_576)
        run_task = asyncio.create_task(conn.run())
        await ws.incoming.put({
            "type": "websocket.receive",
            "text": json.dumps({
                "type": "open",
                "streamId": "u1",
                "endpoint": "terminal/attach",
                "payload": {"args": {}},
            }),
        })
        await asyncio.sleep(0.05)
        payload = {"data": "x" * 80}
        for _ in range(4):
            await ws.incoming.put({
                "type": "websocket.receive",
                "text": json.dumps({
                    "type": "item",
                    "streamId": "u1",
                    "value": payload,
                }),
            })
        await asyncio.sleep(0.2)
        await ws.incoming.put({"type": "websocket.disconnect"})
        await asyncio.wait_for(run_task, timeout=2.0)
        errors = [text for text in ws.sent if '"type":"error"' in text.replace(" ", "")]
        self.assertTrue(errors)
        self.assertIn("uplink-overflow", errors[-1])

    async def test_client_cancel_closes_stream_without_error(self):
        async def source():
            try:
                for index in range(100):
                    yield {"n": index}
                    await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                raise

        class _Gateway:
            def open_stream(self, *args, **kwargs):
                return source()

        gateway = _Gateway()
        ws = _FakeWebSocket()
        conn = RemoteStreamMuxConnection(gateway, ws)
        run_task = asyncio.create_task(conn.run())
        await ws.incoming.put({
            "type": "websocket.receive",
            "text": json.dumps({
                "type": "open",
                "streamId": "c1",
                "endpoint": "demo/stream",
                "payload": {},
            }),
        })
        await asyncio.sleep(0.1)
        await ws.incoming.put({
            "type": "websocket.receive",
            "text": json.dumps({"type": "cancel", "streamId": "c1"}),
        })
        await asyncio.sleep(0.2)
        await ws.incoming.put({"type": "websocket.disconnect"})
        await asyncio.wait_for(run_task, timeout=2.0)
        compact = "".join(ws.sent)
        self.assertNotIn('"type":"error"', compact.replace(" ", ""))
        items = [text for text in ws.sent if '"type":"item"' in text.replace(" ", "")]
        self.assertGreater(len(items), 0)

    async def test_item_after_end_emits_protocol_error(self):
        gateway = _HoldOpenGateway()
        ws = _FakeWebSocket()
        conn = RemoteStreamMuxConnection(gateway, ws, stream_inbox_bytes=4096)
        run_task = asyncio.create_task(conn.run())
        await ws.incoming.put({
            "type": "websocket.receive",
            "text": json.dumps({
                "type": "open",
                "streamId": "e1",
                "endpoint": "terminal/attach",
                "payload": {"args": {}},
            }),
        })
        await asyncio.sleep(0.05)
        await ws.incoming.put({
            "type": "websocket.receive",
            "text": json.dumps({"type": "end", "streamId": "e1"}),
        })
        await ws.incoming.put({
            "type": "websocket.receive",
            "text": json.dumps({
                "type": "item",
                "streamId": "e1",
                "value": {"late": True},
            }),
        })
        await asyncio.sleep(0.15)
        await ws.incoming.put({"type": "websocket.disconnect"})
        await asyncio.wait_for(run_task, timeout=2.0)
        errors = [text for text in ws.sent if '"type":"error"' in text.replace(" ", "")]
        self.assertTrue(any("gateway/protocol" in text or "protocol" in text
                            for text in errors))


if __name__ == "__main__":
    unittest.main()