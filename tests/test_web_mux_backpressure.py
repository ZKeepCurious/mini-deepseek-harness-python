"""remote.mux 连接级下行背压（streamOutboxBytes）。"""

import asyncio
import contextlib
import json
import unittest

from miniharness.web.mux import RemoteStreamMuxConnection


class _FakeGateway:
    def __init__(self, stream):
        self._stream = stream

    def open_stream(self, endpoint, payload, uplink=None, uplink_window=None, principal=None):
        return self._stream


class _FakeWebSocket:
    def __init__(self, delay_s: float = 0.05):
        self.delay_s = delay_s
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
        await asyncio.sleep(self.delay_s)
        self.sent.append(text)

    async def close(self, code=None):
        self._closed = True


class MuxBackpressureTest(unittest.IsolatedAsyncioTestCase):
    async def test_large_stream_completes_under_tight_outbox(self):
        async def source():
            for index in range(12):
                yield {"n": index, "pad": "x" * 200}

        gateway = _FakeGateway(source())
        ws = _FakeWebSocket(delay_s=0.02)
        conn = RemoteStreamMuxConnection(
            gateway, ws, stream_inbox_bytes=262_144, stream_outbox_bytes=400)
        run_task = asyncio.create_task(conn.run())
        await ws.incoming.put({
            "type": "websocket.receive",
            "text": json.dumps({
                "type": "open",
                "streamId": "s1",
                "endpoint": "demo/stream",
                "payload": {},
            }),
        })
        await asyncio.sleep(1.5)
        await ws.incoming.put({"type": "websocket.disconnect"})
        await asyncio.wait_for(run_task, timeout=3.0)
        item_frames = [text for text in ws.sent if '"type":"item"' in text.replace(" ", "")]
        self.assertEqual(len(item_frames), 12)
        self.assertTrue(any('"type":"end"' in text.replace(" ", "") for text in ws.sent))

    async def test_outbox_bound_pauses_producer_without_dropping(self):
        peaks: list[int] = []

        async def source():
            for index in range(8):
                yield {"n": index, "pad": "y" * 300}

        gateway = _FakeGateway(source())
        ws = _FakeWebSocket(delay_s=0.08)
        conn = RemoteStreamMuxConnection(
            gateway, ws, stream_inbox_bytes=262_144, stream_outbox_bytes=500)
        run_task = asyncio.create_task(conn.run())

        async def sample_backlog():
            while not run_task.done():
                peaks.append(conn._queued_bytes)
                await asyncio.sleep(0.005)

        sampler = asyncio.create_task(sample_backlog())
        await ws.incoming.put({
            "type": "websocket.receive",
            "text": json.dumps({
                "type": "open",
                "streamId": "s1",
                "endpoint": "demo/stream",
                "payload": {},
            }),
        })
        await asyncio.sleep(2.0)
        await ws.incoming.put({"type": "websocket.disconnect"})
        await asyncio.wait_for(run_task, timeout=3.0)
        sampler.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sampler
        self.assertGreater(max(peaks), 500)
        self.assertEqual(conn._queued_bytes, 0)


if __name__ == "__main__":
    unittest.main()