"""web 传输层：单条 `/api/remote.mux` WebSocket（对齐 `packages/api/gateway`）。

载体契约（逐条对应上游 stream-server.ts / index.ts）：
  * 单一路径 `/api/remote.mux`（REMOTE_STREAM_MUX_PATH）承载所有 Remote 流，
    对应 `create_mux_websocket` 的 Gateway `RemoteStreamMuxConnection`。
  * 客户端文本帧四型（`parse_remote_stream_client_message`）：

      {type:'open', streamId, endpoint, payload}   —— 打开一个新的下游流
      {type:'cancel', streamId}                    —— 取消一条已打开流
      {type:'item', streamId, value?}              —— rc.1 上行数据帧（无消费者则丢弃）
      {type:'end', streamId}                       —— rc.1 上行半关（无消费者则丢弃）

    binary 消息（非文本帧）→ close 1003（协议错）；JSON/形状非法 → close 1008。
    重复 open（同 streamId 已活跃）→ close 1008（非法 open）。
  * 每条 open 立即转给 `GatewayStreams.open_stream`（gateway 域分发）；流内每
    value 发一个 `item` 帧（streamId + value 恒在——null 是合法 wire 值）；正常
    结束发 `end`；open 内抛错或流内失败 → 该流发 `error` 帧即终态（不补 end，
    上游 stream-server.ts pump catch 同款），不关 WS（与其它流隔离）；错误帧
    自身发送失败 → close 1011。
  * 心跳：transport 级（不归本层）：launcher uvicorn 选项 `ws_ping_interval=2 /
    ws_ping_timeout=4` 对齐上游 gateway heartbeat（缺省 2s Ping + 连续 2 周期
    无 Pong terminate，见 verified-diffs §3.4）。

属性：`RemoteStreamMuxConnection` 持有 active 流的任务集合，dispose 全量取消。

下行背压：连接级 `streamOutboxBytes` 有界写队列（帧入队即计字节，写完释放；
超限则 `_backlog_drained` 暂停各源流读取，对齐 `stream-server.ts` `send` /
`backlogDrained`）。

上行（rc.1）：每条 open 先建自己的有界 `UplinkInbox`（`web/uplink.py`），
`item` 帧按整帧 UTF-8 字节入队、`end` 帧半关；违例（end 后 item → `gateway/protocol`、
超 `streamInboxBytes` → `gateway/uplink-overflow`）以 Remote failure 中止该流并发终态
`error` 帧（上游 pump 的 `control` + `remoteErrorOf(reason)` 分支）。inbox 在 open 之前
建好，客户端紧跟 open 发的 item 等在队列里而不是丢掉（上游 openStream 注释同款）。
`$events` 是网关自有流、无人读上行，open 时立即释放该 inbox（上游 openWireStream）。
"""
from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

from .stream_protocol import (
    REMOTE_STREAM_MUX_PATH,
    StreamProtocolError,
    parse_remote_stream_client_message,
)
from .uplink import (
    DEFAULT_STREAM_INBOX_BYTES,
    DEFAULT_STREAM_OUTBOX_BYTES,
    UplinkInbox,
)

__all__ = [
    "DEFAULT_STREAM_OUTBOX_BYTES",
    "RemoteStreamMuxConnection",
    "REMOTE_STREAM_MUX_PATH",
]

DROP_CODE = 1008
PROTOCOL_CODE = 1003


def _error_frame(stream_id: str, code: str, message: str,
                 details: dict | None = None) -> dict:
    return {"type": "error", "streamId": stream_id,
            "error": {"code": code, "message": message, "details": details or {}}}


class _ActiveStream:
    """一条活跃逻辑流：自己的上行 inbox + 泵任务 + 终止原因。"""

    __slots__ = ("stream_id", "endpoint", "inbox", "task", "failure", "abort_wake")

    def __init__(self, stream_id: str, endpoint: str, inbox: UplinkInbox):
        self.stream_id = stream_id
        self.endpoint = endpoint
        self.inbox = inbox
        self.task: asyncio.Task | None = None
        self.failure: BaseException | None = None
        self.abort_wake = asyncio.Event()


class RemoteStreamMuxConnection:
    """一条 `/api/remote.mux` 连接的流生命周期（打开/上行/取消/写入）。

    @param gateway - `GatewayStreams`（endpoint 分发 + $events 注册表 + 审批桥）。
    @param ws - 一个鸭子类型 websocket：提供 `receive()`（得到
        {'type':'websocket.receive', text|bytes} 或 {'type':'websocket.disconnect'}）、
        `send_text(str)`。
    @param stream_inbox_bytes - 单条逻辑流可缓冲的上行帧字节上限
        （上游 gateway Config `streamInboxBytes`，缺省 262144）。
    @param stream_outbox_bytes - 本连接已排队未写完的下行字节上限（上游
        `streamOutboxBytes`，缺省 1048576）；超限时各源流暂停读取。
    """

    def __init__(self, gateway: Any, ws: Any,
                 stream_inbox_bytes: int = DEFAULT_STREAM_INBOX_BYTES,
                 stream_outbox_bytes: int = DEFAULT_STREAM_OUTBOX_BYTES,
                 peer: Any = None):
        from ..peer_context import owner_peer

        self.gateway = gateway
        self.ws = ws
        self.peer = peer if peer is not None else owner_peer()
        self.stream_inbox_bytes = stream_inbox_bytes
        self.stream_outbox_bytes = stream_outbox_bytes
        self._streams: dict[str, _ActiveStream] = {}
        self._closed = False
        self._queued_bytes = 0
        self._drain_wake: asyncio.Event | None = None
        self._write_tail: asyncio.Future[None] | None = None
        self._abort_wake: asyncio.Event | None = None

    # ---------- 驱动循环 ----------

    async def run(self) -> None:
        """消费客户端帧直至断开；清理所有 active 流。"""
        try:
            while not self._closed:
                message = await self._receive()
                if message is None:
                    break
                await self._dispatch(message["text"])
        finally:
            self._closed = True
            if self._drain_wake is not None:
                self._drain_wake.set()
            self._close_all()

    async def _receive(self) -> dict | None:
        raw = await self.ws.receive()
        kind = raw.get("type") if isinstance(raw, dict) else None
        if kind == "websocket.disconnect":
            return None
        if kind == "websocket.receive":
            if "bytes" in raw:
                await self._close(PROTOCOL_CODE)
                return None
            return {"text": raw.get("text", "")}
        return None

    async def _dispatch(self, text: str) -> None:
        try:
            frame = parse_remote_stream_client_message(text)
        except StreamProtocolError:
            await self._close(DROP_CODE)
            return
        kind = frame["type"]
        if kind == "open":
            await self._open(frame)
        elif kind == "item":
            stream = self._streams.get(frame["streamId"])
            if stream is not None:
                violation = stream.inbox.push(frame.get("value"), _frame_bytes(text))
                if violation is not None:
                    await self._fail_stream(stream, violation)
        elif kind == "end":
            stream = self._streams.get(frame["streamId"])
            if stream is not None:
                stream.inbox.end()
        else:
            self._cancel(frame["streamId"])

    # ---------- open / cancel ----------

    async def _open(self, frame: dict) -> None:
        stream_id = frame["streamId"]
        if stream_id in self._streams:
            await self._close(DROP_CODE)
            return
        endpoint = frame["endpoint"]
        # inbox 先于端点打开建好：客户端紧跟 open 发的 item 排队等待，不丢。
        active = _ActiveStream(stream_id, endpoint, self._new_inbox(endpoint))
        self._streams[stream_id] = active
        try:
            stream = self.gateway.open_stream(
                endpoint, frame["payload"], uplink=active.inbox,
                uplink_window=self._uplink_window(stream_id),
                principal=self.peer.principal)
        except Exception as error:  # noqa: BLE001 - open 内抛错折 error 帧（流内隔离；
            # 上游 pump catch 只发 error、不补 end——error 即该流的终态帧）
            self._streams.pop(stream_id, None)
            active.inbox.fail(error)
            await self._send_failure(stream_id, error)
            return
        task = asyncio.get_running_loop().create_task(self._pump(active, stream))
        active.task = task
        task.add_done_callback(lambda _t: self._streams.pop(stream_id, None))

    def _new_inbox(self, endpoint: str) -> UplinkInbox:
        return UplinkInbox(self.stream_inbox_bytes, endpoint)

    def _uplink_window(self, stream_id: str) -> dict:
        """本载体的上行窗口（上游 stream-server.ts:246-249）。

        `maxBytes` = inbox 字节上限；`frameOverheadBytes` = 一条 `item` 帧紧凑 JSON
        编码相对裸值的 UTF-8 封装开销（`{type:'item',streamId,value:null}` 减 `null`），
        领域方法（如 `terminal/attach`）用它约束在途编码帧字节数。
        """
        envelope = len(json.dumps(
            {"type": "item", "streamId": stream_id, "value": None},
            ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        return {"maxBytes": self.stream_inbox_bytes,
                "frameOverheadBytes": envelope - len("null")}

    async def _pump(self, active: _ActiveStream, stream) -> None:
        from ..peer_context import gateway_peer

        stream_id = active.stream_id
        outcome_failed = False
        outcome_error: BaseException | None = None
        written: asyncio.Future[None] | None = None
        write_failure: BaseException | None = None
        try:
            with gateway_peer(self.peer):
                async for value in stream:
                    if write_failure is not None:
                        raise write_failure
                    payload = json.dumps(
                        {"type": "item", "streamId": stream_id, "value": value},
                        ensure_ascii=False, separators=(",", ":"))
                    written = self._queue_send(payload)
                    written = asyncio.ensure_future(written)

                    def _capture_write_failure(task: asyncio.Task[None]) -> None:
                        nonlocal write_failure
                        if task.cancelled():
                            return
                        err = task.exception()
                        if err is not None and write_failure is None:
                            write_failure = err

                    written.add_done_callback(_capture_write_failure)
                    await self._backlog_drained(active)
                    if active.abort_wake.is_set():
                        break
                if not active.abort_wake.is_set() and written is not None:
                    await written
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001
            outcome_failed = True
            outcome_error = error
        finally:
            active.inbox.fail(_stream_ended())
        if active.abort_wake.is_set():
            if active.failure is not None:
                await self._send_failure(stream_id, active.failure)
            return
        if outcome_failed:
            await self._send_failure(stream_id, outcome_error)
            return
        try:
            await self._send_queued(json.dumps(
                {"type": "end", "streamId": stream_id},
                ensure_ascii=False, separators=(",", ":")))
        except Exception as error:  # noqa: BLE001
            await self._send_failure(stream_id, error)

    def _cancel(self, stream_id: str) -> None:
        """客户端 `cancel`：取消逻辑流并结束任何挂在 uplink 上的读（不发终态帧）。"""
        active = self._streams.pop(stream_id, None)
        if active is None:
            return
        active.abort_wake.set()
        active.inbox.fail(_stream_cancelled())
        if active.task is not None:
            active.task.cancel()

    async def _fail_stream(self, active: _ActiveStream | None,
                           error: BaseException) -> None:
        """上行违例：以该 failure 中止逻辑流并发终态 `error` 帧（上游 pump 的
        `control.signal.aborted` + `remoteErrorOf(reason)` 分支——违例是失败，
        普通取消不是，故只有这里发帧）。"""
        if active is None or active.failure is not None:
            return
        active.failure = error
        active.abort_wake.set()
        active.inbox.fail(error)
        task = active.task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._streams.pop(active.stream_id, None)
        await self._send_failure(active.stream_id, error)

    def _close_all(self) -> None:
        streams = list(self._streams.values())
        self._streams.clear()
        if self._drain_wake is not None:
            self._drain_wake.set()
        for active in streams:
            active.abort_wake.set()
            active.inbox.fail(_stream_socket_closed())
            if active.task is not None:
                active.task.cancel()

    # ---------- 下行写队列（连接级背压，对齐 stream-server.ts send/backlogDrained） ----------

    async def _backlog_drained(self, active: _ActiveStream) -> None:
        while (self._queued_bytes > self.stream_outbox_bytes and not self._closed
               and not active.abort_wake.is_set()):
            self._drain_wake = asyncio.Event()
            drain = asyncio.create_task(self._drain_wake.wait())
            abort = asyncio.create_task(active.abort_wake.wait())
            done, pending = await asyncio.wait(
                [drain, abort], return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.gather(*pending, return_exceptions=True)

    def _queue_send(self, text: str) -> asyncio.Future[None]:
        """入队一帧（立即计 backlog 字节）；返回该帧写完的 Future（上游 `send`）。"""
        nbytes = _frame_bytes(text)
        self._queued_bytes += nbytes
        loop = asyncio.get_running_loop()
        delivery = loop.create_future()

        def settled() -> None:
            self._queued_bytes -= nbytes
            if self._queued_bytes > self.stream_outbox_bytes:
                return
            wake = self._drain_wake
            if wake is not None:
                wake.set()
                self._drain_wake = None

        prior = self._write_tail

        async def deliver() -> None:
            if prior is not None:
                with contextlib.suppress(Exception):
                    await prior
            try:
                await self._send_text_immediate(text)
                settled()
                delivery.set_result(None)
            except Exception as error:  # noqa: BLE001
                settled()
                delivery.set_exception(error)

        self._write_tail = delivery
        asyncio.create_task(deliver())
        return delivery

    async def _send_queued(self, text: str) -> None:
        await self._queue_send(text)

    # ---------- 底层写 ----------

    async def _send_failure(self, stream_id: str, error: Any) -> None:
        """发一条终态 `error` 帧；帧本身写不出去 → close 1011（物理代次失败）。"""
        try:
            await self._send_queued(json.dumps(_error_frame(
                stream_id, _failure_code(error), str(error),
                getattr(error, "details", None)), ensure_ascii=False, separators=(",", ":")))
        except Exception:  # noqa: BLE001 - 错误帧发送失败 → close 1011
            await self._close(1011)

    async def _send_text_immediate(self, text: str) -> None:
        if self._closed:
            raise RuntimeError("api gateway: Remote stream socket is closed")
        try:
            await self.ws.send_text(text)
        except Exception:  # noqa: BLE001 - 连接不可写
            self._closed = True
            raise

    async def _close(self, code: int) -> None:
        if self._closed:
            return
        self._closed = True
        if self._drain_wake is not None:
            self._drain_wake.set()
        if self._abort_wake is not None:
            self._abort_wake.set()
        try:
            await self.ws.close(code=code)
        except Exception:  # noqa: BLE001 - close 尽力而为
            pass
        self._close_all()

    def dispose(self) -> None:
        self._closed = True
        self._close_all()


def _frame_bytes(text: str) -> int:
    """一条客户端帧的 UTF-8 字节长（上游 `Buffer.byteLength(text, 'utf8')`）。"""
    return len(text.encode("utf-8"))


def _stream_ended() -> RuntimeError:
    return RuntimeError("api gateway: Remote stream ended")


def _stream_cancelled() -> RuntimeError:
    return RuntimeError("api gateway: Remote stream cancelled")


def _stream_socket_closed() -> RuntimeError:
    return RuntimeError("api gateway: Remote stream socket closed")


def _failure_code(error: Any) -> str:
    """把 open/流内异常折成 RPC 码（TypertGatewayError→gateway/internal，abort→gateway/cancelled）。"""
    if getattr(error, "code", None) in (
            "gateway/arguments-invalid", "session/not-found", "gateway/internal",
            "gateway/cancelled"):
        return error.code
    if getattr(error, "code", None):
        return error.code
    if getattr(error, "name", None) == "AbortError" or isinstance(
            error, (asyncio.CancelledError,)):
        return "gateway/cancelled"
    return "gateway/internal"


def serve_websocket(gateway: Any, websocket: Any) -> "RemoteStreamMuxConnection":
    """把一条已接受的 WebSocket 会话交给 mux 连接（server.py 调用）。"""
    conn = RemoteStreamMuxConnection(gateway, websocket)
    return conn
