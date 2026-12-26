from __future__ import annotations

from typing import Any

from superagent.sources.github_read import github_thread_context
from superagent.sources.github_trigger import SOURCE

OBSERVED = {
    "issues": "observeIssues",
    "pulls": "observePulls",
    "comments": "observeComments",
    "ci": "observeCi",
}


def _scope_of(meta: dict[str, Any]) -> str | None:
    if meta.get("ci") is True:
        return "ci" if isinstance(meta.get("branch"), str) else None
    kind = meta.get("kind")
    if kind == "issue":
        return "issues"
    if kind == "pull":
        return "pulls"
    if kind in ("conversation", "inline", "review"):
        return "comments"
    return None


def _default_github_config(_config: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "repository": "",
        "cli": "",
        "pollSeconds": 60,
        "failuresBeforeError": 3,
        "observeIssues": False,
        "observePulls": False,
        "observeComments": False,
        "observeCi": False,
    }


def github_scope(input: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    meta = input.get("meta") or {}
    row = _scope_of(meta)
    observed = row is not None and bool(config.get(OBSERVED[row], False))
    return {"listened": True, "observed": observed, **({"row": row} if row else {})}


def github_config_schema(raw: dict[str, Any]) -> dict[str, Any]:
    base = _default_github_config()
    merged = {**base, **(raw or {})}
    if merged.get("pollSeconds", 60) < 60:
        raise ValueError("pollSeconds")
    return merged


GITHUB_KIND: dict[str, Any] = {
    "kind": SOURCE,
    "health": ["github"],
    "schema": github_config_schema,
    "scope": github_scope,
    "threadContext": github_thread_context(),
    "find": lambda query: {
        "threads": [],
        "terms": [],
    },
}