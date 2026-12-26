"""Fork 切点解析（对齐 packages/api/session-controller/src/fork-cut.ts）。"""

from __future__ import annotations

from typing import Any

__all__ = [
    "ForkCut",
    "fork_unavailable_message",
    "parse_fork_cut",
    "resolve_fork_boundary",
]


ForkCut = dict[str, Any]


def _ends_standalone_tail(event: dict) -> bool:
    etype = event.get("type")
    if etype in ("turn/start", "step/start", "agent/inbox/spliced"):
        return True
    return etype == "user/message" and event.get("surfaceOp") == "append"


def _through_standalone_tail(stored: list[dict], start: dict) -> dict:
    last = start
    start_seq = start.get("seq")
    if not isinstance(start_seq, int):
        return last
    for event in stored:
        if not isinstance(event.get("seq"), int) or event["seq"] <= start_seq:
            continue
        if _ends_standalone_tail(event):
            break
        last = event
    return last


def _is_context_snapshot(event: dict) -> bool:
    if event.get("type") != "user/message":
        return False
    data = event.get("data") or {}
    source = data.get("source") or {}
    return isinstance(source, dict) and source.get("form") == "snapshot"


def _message_id(event: dict) -> str | None:
    data = event.get("data") or {}
    mid = data.get("id")
    if isinstance(mid, str) and mid != "":
        return mid
    message = data.get("message") or {}
    mid = message.get("id")
    return mid if isinstance(mid, str) and mid != "" else None


def _find_message(stored: list[dict], message_id: str) -> dict | None:
    for event in stored:
        if event.get("type") == "user/message" and _message_id(event) == message_id:
            return event
    return None


def _boundary_before_message(stored: list[dict], message_id: str) -> dict | None:
    message = _find_message(stored, message_id)
    if message is None or not isinstance(message.get("seq"), int):
        return None
    seq = message["seq"]
    before = [event for event in stored if isinstance(event.get("seq"), int) and event["seq"] < seq]
    turn_start = None
    for event in reversed(before):
        if event.get("type") == "turn/start":
            turn_start = event
            break
    if turn_start is None or not isinstance(turn_start.get("seq"), int):
        return None
    turn_start_seq = turn_start["seq"]
    if any(event.get("type") == "turn/end"
           and isinstance(event.get("seq"), int)
           and event["seq"] > turn_start_seq
           for event in before):
        return None
    step_start = None
    for event in reversed(before):
        if (event.get("type") == "step/start"
                and isinstance(event.get("seq"), int)
                and event["seq"] > turn_start_seq):
            step_start = event
            break
    if step_start is None or not isinstance(step_start.get("seq"), int):
        return None
    step_start_seq = step_start["seq"]
    same_step = [
        event for event in before
        if isinstance(event.get("seq"), int)
        and event["seq"] > step_start_seq
        and not _is_context_snapshot(event)
    ]
    if any(event.get("type") == "user/message" for event in same_step):
        return same_step[-1] if same_step else None
    previous_step_end = None
    for event in reversed(before):
        if (event.get("type") == "step/end"
                and isinstance(event.get("seq"), int)
                and turn_start_seq < event["seq"] < step_start_seq):
            previous_step_end = event
            break
    completed = previous_step_end
    if completed is None:
        for event in reversed(before):
            if (event.get("type") == "turn/end"
                    and isinstance(event.get("seq"), int)
                    and event["seq"] < turn_start_seq):
                completed = event
                break
    if completed is None:
        return None
    return _through_standalone_tail(stored, completed)


def resolve_fork_boundary(stored: list[dict], cut: ForkCut) -> int | None:
    kind = cut.get("kind")
    if kind == "exact":
        seq = cut.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0:
            return None
        if seq >= len(stored):
            return None
        event = stored[seq]
        return seq if event.get("seq") == seq else None
    if kind == "latest-completed-turn":
        turn_end = None
        for event in reversed(stored):
            if event.get("type") == "turn/end":
                turn_end = event
                break
        if turn_end is None:
            return None
        return _through_standalone_tail(stored, turn_end).get("seq")
    if kind == "latest-started":
        if not any(event.get("type") == "turn/start" for event in stored):
            return None
        last = stored[-1] if stored else None
        return last.get("seq") if last is not None else None
    if kind == "message-before":
        message_id = cut.get("messageId")
        if not isinstance(message_id, str) or message_id == "":
            return None
        boundary = _boundary_before_message(stored, message_id)
        return boundary.get("seq") if boundary is not None else None
    return None


def fork_unavailable_message(session_id: str, stored: list[dict], cut: ForkCut) -> str:
    kind = cut.get("kind")
    if kind == "exact":
        seq = cut.get("seq")
        last = stored[-1]["seq"] if stored else "none"
        return (f'event {seq} does not exist in session "{session_id}" '
                f"(last seq: {last})")
    if kind == "latest-completed-turn":
        return f'session "{session_id}" has no completed turn to fork from'
    if kind == "latest-started":
        return f'session "{session_id}" has no started turn to fork from'
    if kind == "message-before":
        message_id = cut.get("messageId", "")
        return (f'session "{session_id}" has no stored cut before message '
                f'"{message_id}"')
    return f'session "{session_id}" has no fork cut available'


def parse_fork_cut(payload: dict) -> ForkCut:
    """从 RPC 载荷解析 ForkCut（对齐 SessionForkRequest；保留 atSeq 兼容）。"""
    fork_cut = payload.get("forkCut")
    if fork_cut is not None:
        if not isinstance(fork_cut, dict):
            raise ValueError("forkCut must be an object")
        kind = fork_cut.get("kind")
        if kind == "exact":
            seq = fork_cut.get("seq")
            if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0:
                raise ValueError("forkCut.seq must be a non-negative safe integer")
            return {"kind": "exact", "seq": seq}
        if kind == "latest-completed-turn":
            return {"kind": "latest-completed-turn"}
        if kind == "latest-started":
            return {"kind": "latest-started"}
        if kind == "message-before":
            message_id = fork_cut.get("messageId")
            if not isinstance(message_id, str) or message_id == "":
                raise ValueError("forkCut.messageId must be a non-empty string")
            return {"kind": "message-before", "messageId": message_id}
        raise ValueError("forkCut.kind is not supported")
    at_seq = payload.get("atSeq")
    if at_seq is None:
        return {"kind": "latest-completed-turn"}
    if not isinstance(at_seq, int) or isinstance(at_seq, bool) or at_seq < 0:
        raise ValueError("atSeq must be a non-negative safe integer")
    return {"kind": "exact", "seq": at_seq}