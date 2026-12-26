"""从环境变量装配 remote-access policy（生产默认可选）。"""
from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

__all__ = ["apply_env_remote_access_policies"]


def apply_env_remote_access_policies(ctx: Any) -> Callable[[], None]:
    access = ctx.get("remoteAccess") if ctx is not None else None
    if access is None:
        return lambda: None
    raw = os.environ.get("MINIHARNESS_OBSERVER_BINDINGS_JSON")
    if not isinstance(raw, str) or raw.strip() == "":
        return lambda: None
    bindings_spec = json.loads(raw)
    if not isinstance(bindings_spec, list):
        raise ValueError("MINIHARNESS_OBSERVER_BINDINGS_JSON must be a JSON array")

    def bindings(_principal: dict[str, Any]) -> list[dict]:
        return list(bindings_spec)

    return access.register_policy("observer", {"bindings": bindings})