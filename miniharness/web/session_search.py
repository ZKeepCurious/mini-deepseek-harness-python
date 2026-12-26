"""session/search 经 sessionQuery 的授权有界检索（对齐 session-controller/list.ts search）。"""

from __future__ import annotations

from typing import Any, Callable

from ..session_query.config import SessionQueryError

SEARCH_PROVIDER_CALL_LIMIT = 100
_MESSAGE_TYPES = frozenset({"user/message", "assistant/message"})


def _visible_session_ids(records: list[dict]) -> set[str]:
    visible: set[str] = set()
    for record in records:
        header = record.get("header") or {}
        session_id = header.get("id")
        if not isinstance(session_id, str) or session_id == "":
            continue
        if header.get("cwd") is None:
            continue
        if header.get("origin") in ("subagent", "side"):
            continue
        visible.add(session_id)
    return visible


def run_session_search(
    provider: Any,
    query: str,
    *,
    result_limit: int,
    snippet_max: int,
    truncate_code_points: Callable[[str, int], str],
) -> dict[str, Any]:
    visible_ids = _visible_session_ids(provider.list_sessions())
    if not visible_ids:
        return {"items": [], "hasMore": False}

    authorized: list[dict[str, str]] = []
    accepted_ids: set[str] = set()
    seen_cursors: set[Any] = set()
    cursor: Any = None
    provider_calls = 0
    page_limit = result_limit

    while len(authorized) <= result_limit:
        if provider_calls >= SEARCH_PROVIDER_CALL_LIMIT:
            raise RuntimeError(
                f"session search provider exceeded the {SEARCH_PROVIDER_CALL_LIMIT}-call work budget")
        provider_calls += 1
        request: dict[str, Any] = {
            "query": query,
            "eventFilters": [
                {"kind": "type", "values": sorted(_MESSAGE_TYPES)},
                {"kind": "surface", "values": ["current"]},
            ],
            "limit": page_limit,
        }
        if cursor is not None:
            request["cursor"] = cursor
        try:
            page = provider.search(request)
        except SessionQueryError as error:
            if (cursor is None
                    and error.code == "SESSION_QUERY_INVALID_LIMIT"
                    and page_limit > 1):
                page_limit = max(1, page_limit // 2)
                continue
            if cursor is not None and error.code == "SESSION_QUERY_STALE_CURSOR":
                authorized.clear()
                accepted_ids.clear()
                seen_cursors.clear()
                cursor = None
                continue
            raise

        items = page.get("items") or []
        if len(items) > page_limit:
            raise RuntimeError(
                f"session search provider returned {len(items)} items; "
                f"maximum is {page_limit}")
        for hit in items:
            if len(authorized) > result_limit:
                continue
            header = hit.get("header") or {}
            session_id = header.get("id")
            best = hit.get("bestMatch") or {}
            if session_id not in visible_ids:
                continue
            if best.get("sessionId") != session_id:
                continue
            if best.get("surface") != "current":
                continue
            if best.get("type") not in _MESSAGE_TYPES:
                continue
            if session_id in accepted_ids:
                continue
            from ..invocation_context import current_invocation
            from .access_filter import resource_allows

            ctx = getattr(provider, "ctx", None)
            access = ctx.get("remoteAccess") if ctx is not None else None
            invocation = current_invocation()
            if (invocation is not None
                    and invocation.principal.get("kind") not in (None, "owner")
                    and not resource_allows(access, {"kind": "session", "id": session_id})):
                continue
            accepted_ids.add(session_id)
            snippet = best.get("snippet")
            if not isinstance(snippet, str):
                snippet = ""
            authorized.append({
                "sessionId": session_id,
                "snippet": truncate_code_points(snippet, snippet_max),
            })

        next_cursor = page.get("nextCursor")
        if next_cursor is not None:
            if next_cursor in seen_cursors:
                raise RuntimeError("session search provider repeated a continuation cursor")
            seen_cursors.add(next_cursor)
        if len(authorized) > result_limit or next_cursor is None:
            break
        cursor = next_cursor

    return {
        "items": authorized[:result_limit],
        "hasMore": len(authorized) > result_limit,
    }