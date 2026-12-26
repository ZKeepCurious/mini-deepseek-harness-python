"""Peer 注册表：owner token、launch → access、/connect 换票。"""
from __future__ import annotations

import os
import secrets
import threading
from typing import Any

from ..core.scope import Context, Service
from ..peer_context import GatewayPeer, owner_peer

__all__ = ["PeerRegistry", "install_peer_registry"]


class PeerRegistry(Service):
    provide = "peers"

    def __init__(self, ctx: Context, *, owner_token: str | None = None):
        super().__init__(ctx)
        self._lock = threading.Lock()
        self._owner_token = owner_token or os.environ.get("MINIHARNESS_WEB_TOKEN")
        self._access: dict[str, GatewayPeer] = {}
        self._launch: dict[str, dict[str, Any]] = {}
        self._load_launch_from_environ()

    def _load_launch_from_environ(self) -> None:
        prefix = "MINIHARNESS_LAUNCH_"
        for key, value in os.environ.items():
            if not key.startswith(prefix) or not value:
                continue
            name = key[len(prefix):]
            parts = value.split(":", 2)
            if len(parts) < 2:
                continue
            kind, principal_id = parts[0], parts[1]
            principal = {"kind": kind, "id": principal_id}
            if len(parts) == 3 and parts[2]:
                principal["role"] = parts[2]
            self._launch[name] = {"principal": principal, "single_use": True}

    def register_launch(self, launch_id: str, principal: dict[str, Any], *,
                        single_use: bool = True) -> None:
        with self._lock:
            self._launch[launch_id] = {"principal": dict(principal), "single_use": single_use}

    def accepts_bearer(self, token: str) -> bool:
        if self._owner_token is not None and secrets.compare_digest(token, self._owner_token):
            return True
        with self._lock:
            peer = self._access.get(token)
        return peer is not None and not peer.disposed

    def resolve_bearer(self, token: str | None) -> GatewayPeer:
        if token is None or token == "":
            return owner_peer()
        if self._owner_token is not None and secrets.compare_digest(token, self._owner_token):
            return owner_peer("owner-bearer")
        with self._lock:
            peer = self._access.get(token)
        if peer is None:
            return owner_peer()
        if peer.disposed:
            raise RuntimeError("gateway/peer-disposed")
        return peer

    def establish(self, launch_token: str, interactions: str) -> dict[str, Any]:
        if interactions not in ("answer", "none"):
            raise ValueError("interactions must be answer or none")
        with self._lock:
            slot = self._launch.get(launch_token)
            if slot is None:
                raise KeyError(launch_token)
            if slot.get("consumed"):
                raise KeyError(launch_token)
            if slot.get("single_use", True):
                slot["consumed"] = True
            principal = dict(slot["principal"])
        access = secrets.token_urlsafe(32)
        peer = GatewayPeer(
            peer_id=access[:12],
            principal=principal,
            interactions=interactions,
        )
        with self._lock:
            self._access[access] = peer
        return {"accessToken": access, "principal": principal, "interactions": interactions}

    def dispose_access(self, token: str) -> None:
        with self._lock:
            peer = self._access.pop(token, None)
        if peer is not None:
            self._access[token] = GatewayPeer(
                peer.peer_id, peer.principal, peer.interactions, disposed=True)


def install_peer_registry(ctx: Context) -> PeerRegistry:
    existing = ctx.get("peers")
    if existing is not None:
        return existing
    return PeerRegistry(ctx)