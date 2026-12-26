"""fork-cut 切点解析（对齐 session-controller/fork-cut.ts）。"""
import unittest

from miniharness.web.fork_cut import (
    fork_unavailable_message,
    parse_fork_cut,
    resolve_fork_boundary,
)


def _ev(seq, etype, **extra):
    event = {"type": etype, "seq": seq, "time": seq, "data": extra.get("data", {})}
    if "surfaceOp" in extra:
        event["surfaceOp"] = extra["surfaceOp"]
    return event


class TestForkCut(unittest.TestCase):
    def test_latest_completed_turn_rejects_incomplete_turn(self):
        stored = [
            _ev(0, "turn/start", data={"turn": 1}),
            _ev(1, "step/start", data={"turn": 1, "step": 1}),
            _ev(2, "user/message", surfaceOp="append", data={"id": "m1"}),
        ]
        self.assertIsNone(resolve_fork_boundary(stored, {"kind": "latest-completed-turn"}))

    def test_latest_completed_turn_includes_standalone_tail(self):
        stored = [
            _ev(0, "turn/start"),
            _ev(1, "step/start"),
            _ev(2, "user/message", surfaceOp="append", data={"id": "m1"}),
            _ev(3, "turn/end", data={"reason": {"kind": "stop"}}),
            _ev(4, "tool/call", data={"callId": "c1"}),
        ]
        boundary = resolve_fork_boundary(stored, {"kind": "latest-completed-turn"})
        self.assertEqual(boundary, 4)

    def test_latest_completed_turn_stops_at_next_turn_start(self):
        stored = [
            _ev(0, "turn/end", data={"reason": {"kind": "stop"}}),
            _ev(1, "tool/call", data={"callId": "c1"}),
            _ev(2, "turn/start", data={"turn": 2}),
        ]
        boundary = resolve_fork_boundary(stored, {"kind": "latest-completed-turn"})
        self.assertEqual(boundary, 1)

    def test_latest_started_requires_turn_start(self):
        stored = [_ev(0, "user/message", surfaceOp="append", data={"id": "m1"})]
        self.assertIsNone(resolve_fork_boundary(stored, {"kind": "latest-started"}))

    def test_latest_started_returns_last_seq(self):
        stored = [
            _ev(0, "turn/start", data={"turn": 1}),
            _ev(1, "user/message", surfaceOp="append", data={"message": {"id": "m1"}}),
        ]
        self.assertEqual(resolve_fork_boundary(stored, {"kind": "latest-started"}), 1)

    def test_message_before_later_user_in_same_step(self):
        stored = [
            _ev(0, "turn/start", data={"turn": 1}),
            _ev(1, "step/start", data={"turn": 1, "step": 1}),
            _ev(2, "user/message", surfaceOp="append",
                 data={"id": "m1", "message": {"id": "m1"}}),
            _ev(3, "user/message", surfaceOp="append",
                 data={"id": "m2", "message": {"id": "m2"}}),
        ]
        cut = {"kind": "message-before", "messageId": "m2"}
        self.assertEqual(resolve_fork_boundary(stored, cut), 2)

    def test_message_before_unknown_id(self):
        stored = [_ev(0, "turn/end", data={"reason": {"kind": "stop"}})]
        self.assertIsNone(resolve_fork_boundary(
            stored, {"kind": "message-before", "messageId": "missing"}))

    def test_parse_fork_cut_message_before(self):
        self.assertEqual(
            parse_fork_cut({"forkCut": {"kind": "message-before", "messageId": "m1"}}),
            {"kind": "message-before", "messageId": "m1"},
        )

    def test_parse_fork_cut_at_seq_compat(self):
        self.assertEqual(parse_fork_cut({"atSeq": 3}), {"kind": "exact", "seq": 3})
        self.assertEqual(parse_fork_cut({}), {"kind": "latest-completed-turn"})

    def test_fork_unavailable_messages(self):
        stored = [_ev(0, "turn/end", data={"reason": {"kind": "stop"}})]
        msg = fork_unavailable_message("s1", stored, {"kind": "exact", "seq": 9})
        self.assertIn("event 9", msg)
        self.assertIn("s1", msg)