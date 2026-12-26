"""Gateway 调用上下文（上游 `ctx.invocation` 的 mini 面）。"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

__all__ = ["GatewayInvocation", "current_invocation", "gateway_invocation"]

_current: contextvars.ContextVar["GatewayInvocation | None"] = contextvars.ContextVar(
    "gateway_invocation", default=None)


@dataclass(frozen=True)
class GatewayInvocation:
    endpoint: str
    principal: dict[str, Any]
    args: dict[str, Any]


def current_invocation() -> GatewayInvocation | None:
    return _current.get()


@contextmanager
def gateway_invocation(endpoint: str, principal: dict[str, Any],
                       args: dict[str, Any]) -> Iterator[GatewayInvocation]:
    inv = GatewayInvocation(endpoint, principal, dict(args))
    token = _current.set(inv)
    try:
        yield inv
    finally:
        try:
            _current.reset(token)
        except ValueError:
            # async 流 `aclose()` 可能在另一 Context 结束，Token 无法 reset。
            _current.set(None)