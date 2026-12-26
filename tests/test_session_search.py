"""session/search 授权过滤与 provider 工作预算（对齐 session-controller/list.ts search）。"""

import unittest

from miniharness.session_query.config import SessionQueryError
from miniharness.web.api import _truncate_code_points
from miniharness.web.session_search import (
    SEARCH_PROVIDER_CALL_LIMIT,
    run_session_search,
)


def _record(session_id: str, *, cwd: str | None = "/", origin: str | None = None) -> dict:
    header: dict = {"id": session_id, "createdAt": 0}
    if cwd is not None:
        header["cwd"] = cwd
    if origin is not None:
        header["origin"] = origin
    return {"header": header}


def _hit(session_id: str, snippet: str = "match") -> dict:
    return {
        "header": {"id": session_id},
        "bestMatch": {
            "sessionId": session_id,
            "surface": "current",
            "type": "user/message",
            "snippet": snippet,
        },
    }


class _FakeProvider:
    def __init__(self, records: list[dict], pages: list[dict]):
        self._records = records
        self._pages = list(pages)
        self.calls = 0

    def list_sessions(self) -> list[dict]:
        return self._records

    def search(self, request: dict) -> dict:
        self.calls += 1
        if not self._pages:
            return {"items": [], "nextCursor": None}
        page = self._pages.pop(0)
        return page


class SessionSearchUnitTest(unittest.TestCase):
    def test_skips_subagent_side_and_missing_cwd(self):
        records = [
            _record("visible", cwd="/proj"),
            _record("sub", cwd="/proj", origin="subagent"),
            _record("side", cwd="/proj", origin="side"),
            _record("no-cwd", cwd=None),
        ]
        provider = _FakeProvider(records, [{"items": [
            _hit("visible"),
            _hit("sub", "sub-hit"),
            _hit("side", "side-hit"),
            _hit("no-cwd", "cwd-hit"),
        ], "nextCursor": None}])
        value = run_session_search(
            provider, "q", result_limit=20, snippet_max=240,
            truncate_code_points=_truncate_code_points,
        )
        self.assertEqual(value["items"], [{"sessionId": "visible", "snippet": "match"}])
        self.assertFalse(value["hasMore"])

    def test_has_more_when_authorized_exceeds_limit(self):
        records = [_record(f"s{i}", cwd="/p") for i in range(5)]
        provider = _FakeProvider(records, [
            {"items": [_hit(f"s{i}", f"t{i}") for i in range(3)], "nextCursor": 1},
            {"items": [_hit(f"s{i}", f"t{i}") for i in range(3, 5)], "nextCursor": None},
        ])
        value = run_session_search(
            provider, "t", result_limit=3, snippet_max=240,
            truncate_code_points=_truncate_code_points,
        )
        self.assertEqual(len(value["items"]), 3)
        self.assertTrue(value["hasMore"])

    def test_paginates_until_limit_or_no_cursor(self):
        records = [_record(f"s{i}", cwd="/p") for i in range(4)]
        provider = _FakeProvider(records, [
            {"items": [_hit("s0"), _hit("s1")], "nextCursor": 2},
            {"items": [_hit("s2"), _hit("s3")], "nextCursor": None},
        ])
        value = run_session_search(
            provider, "x", result_limit=3, snippet_max=240,
            truncate_code_points=_truncate_code_points,
        )
        self.assertEqual(len(value["items"]), 3)
        self.assertTrue(value["hasMore"])
        self.assertEqual(provider.calls, 2)

    def test_provider_call_budget(self):
        class EndlessNext(_FakeProvider):
            def search(self, request: dict) -> dict:
                self.calls += 1
                return {"items": [], "nextCursor": self.calls}

        provider = EndlessNext([_record("s0")], [])
        with self.assertRaises(RuntimeError) as ctx:
            run_session_search(
                provider, "q", result_limit=1, snippet_max=10,
                truncate_code_points=_truncate_code_points,
            )
        self.assertIn(str(SEARCH_PROVIDER_CALL_LIMIT), str(ctx.exception))
        self.assertEqual(provider.calls, SEARCH_PROVIDER_CALL_LIMIT)

    def test_halves_page_limit_on_invalid_limit_at_start(self):
        class HalvingProvider(_FakeProvider):
            def __init__(self):
                super().__init__([_record("s0")], [])
                self.limits_seen: list[int] = []

            def search(self, request: dict) -> dict:
                self.limits_seen.append(request["limit"])
                if len(self.limits_seen) == 1:
                    raise SessionQueryError("bad limit", "SESSION_QUERY_INVALID_LIMIT")
                return {"items": [_hit("s0")], "nextCursor": None}

        provider = HalvingProvider()
        value = run_session_search(
            provider, "q", result_limit=8, snippet_max=10,
            truncate_code_points=_truncate_code_points,
        )
        self.assertEqual(value["items"][0]["sessionId"], "s0")
        self.assertEqual(provider.limits_seen, [8, 4])

    def test_stale_cursor_restarts_scan(self):
        class StaleProvider(_FakeProvider):
            def search(self, request: dict) -> dict:
                self.calls += 1
                if self.calls == 1:
                    return {"items": [_hit("s0")], "nextCursor": 1}
                if self.calls == 2:
                    raise SessionQueryError("stale", "SESSION_QUERY_STALE_CURSOR")
                return {"items": [_hit("s1")], "nextCursor": None}

        provider = StaleProvider([_record("s0"), _record("s1")], [])
        value = run_session_search(
            provider, "q", result_limit=5, snippet_max=10,
            truncate_code_points=_truncate_code_points,
        )
        self.assertEqual([item["sessionId"] for item in value["items"]], ["s1"])
        self.assertEqual(provider.calls, 3)

    def test_rejects_oversized_provider_page(self):
        provider = _FakeProvider(
            [_record("s0")],
            [{"items": [_hit("s0"), _hit("s0", "b")], "nextCursor": None}],
        )
        with self.assertRaises(RuntimeError) as ctx:
            run_session_search(
                provider, "q", result_limit=1, snippet_max=10,
                truncate_code_points=_truncate_code_points,
            )
        self.assertIn("maximum is 1", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()