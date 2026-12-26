"""Gateway 连接级 Peer（principal + interactions）。"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

__all__ = ["GatewayPeer", "current_peer", "gateway_peer", "owner_peer"]


@dataclass(frozen=True)
class GatewayPeer:
    peer_id: str
    principal: dict[str, Any]
    interactions: str  # "answer" | "none"
    disposed: bool = False

    @property
    def answers(self) -> bool:
        return self.principal.get("kind") in (None, "owner") or self.interactions == "answer"


def owner_peer(peer_id: str = "owner") -> GatewayPeer:
    return GatewayPeer(peer_id, {"kind": "owner"}, "answer")


_current: contextvars.ContextVar[GatewayPeer | None] = contextvars.ContextVar(
    "gateway_peer", default=None)


def current_peer() -> GatewayPeer:
    peer = _current.get()
    if peer is None:
        return owner_peer()
    if peer.disposed:
        raise RuntimeError("gateway/peer-disposed")
    return peer


@contextmanager
def gateway_peer(peer: GatewayPeer | None) -> Iterator[GatewayPeer]:
    active = peer if peer is not None else owner_peer()
    token = _current.set(active)
    try:
        yield active
    finally:
        _current.reset(token)