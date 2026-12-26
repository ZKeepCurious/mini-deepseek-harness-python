from __future__ import annotations

from typing import Any

from superagent.sources.feishu_read import feishu_thread_context
from superagent.sources.feishu_trigger import SOURCE


def feishu_config_schema(raw: dict[str, Any]) -> dict[str, Any]:
    base = {"readPageSize": 20, "pollSeconds": 60, "failuresBeforeError": 3}
    merged = {**base, **(raw or {})}
    if merged["readPageSize"] < 1:
        raise ValueError("readPageSize")
    return merged


def feishu_scope(_input: dict[str, Any], _config: dict[str, Any]) -> dict[str, Any]:
    return {"listened": True, "observed": False}


FEISHU_KIND: dict[str, Any] = {
    "kind": SOURCE,
    "health": ["feishu"],
    "schema": feishu_config_schema,
    "scope": feishu_scope,
    "threadContext": feishu_thread_context(),
}