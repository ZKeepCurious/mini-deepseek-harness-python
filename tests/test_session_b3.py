"""040 B3：V4 增量事件读入与 Jsonl 往返。"""
import tempfile
import unittest
from pathlib import Path

from miniharness.core.session.persistence import JsonlPersistence, load_events_checked
from miniharness.core.session.types import KNOWN_TYPES

_ALPHA_V4_PAYLOADS = {
    "action-cards/decision": {
        "cardId": "card-1", "phase": "proposed", "action": "approve",
        "data": {"choice": "yes"},
    },
    "environment/change": {"id": "env-default"},
    "model/selection": {"provider": "deepseek", "model": "chat"},
    "subagent/catalog": {
        "version": 3,
        "catalog": {
            "mode": "continuable",
            "childId": "child-1",
            "childCreatedAt": 1000,
            "name": "worker",
            "label": "Worker",
        },
    },
    "subagent/model-selection-policy": {"allowedModels": [{"provider": "p", "model": "m"}]},
    "team/mode": {"enabled": True},
    "web/deepseek-search-llm-request": {
        "endpoint": "https://api.deepseek.com",
        "apiVersion": "v1",
        "body": {
            "model": "deepseek-chat",
            "max_tokens": 1,
            "messages": [{"role": "user", "content": [{"type": "text", "text": "q"}]}],
            "tools": [{
                "type": "web_search_20250305",
                "name": "web_search",
                "max_uses": 1,
            }],
        },
    },
    "workspace-root/change": {"cwd": "/work/proj"},
}


class TestSessionB3AlphaEvents(unittest.TestCase):
    def test_known_types_include_alpha_delta(self):
        for name in _ALPHA_V4_PAYLOADS:
            self.assertIn(name, KNOWN_TYPES)

    def test_load_events_checked_accepts_alpha_sequence(self):
        events = [
            {"type": etype, "seq": index, "time": index, "data": data}
            for index, (etype, data) in enumerate(_ALPHA_V4_PAYLOADS.items())
        ]
        loaded = load_events_checked(events)
        self.assertEqual(len(loaded), len(_ALPHA_V4_PAYLOADS))

    def test_load_events_checked_accepts_retired_workflow_events(self):
        events = [
            {"type": "tool-workflow/run-start", "seq": 0, "time": 0,
             "data": {"runId": "r1", "name": "flow"}},
            {"type": "tool-workflow/run-end", "seq": 1, "time": 1,
             "data": {"runId": "r1", "stopReason": "completed"}},
        ]
        load_events_checked(events)

    def test_jsonl_persistence_roundtrip_environment_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            pers = JsonlPersistence(Path(tmp), compression="none")
            session_id = "session-env-read"
            pers.append(session_id, {
                "type": "environment/change",
                "seq": 0,
                "time": 1,
                "data": {"id": "env-a"},
            })
            pers.flush()
            raw = pers.load(session_id)
            load_events_checked(raw)
            self.assertEqual(raw[0]["type"], "environment/change")
            self.assertEqual(raw[0]["data"]["id"], "env-a")


if __name__ == "__main__":
    unittest.main()