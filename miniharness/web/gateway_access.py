"""Gateway 非 owner 访前 `remoteAccess.decide`（对齐 index.ts prepareInvocation）。"""
from __future__ import annotations

from typing import Any

from .call_resources import call_resources

__all__ = ["gate_remote_access", "normalize_principal"]


def normalize_principal(principal: dict[str, Any] | None) -> dict[str, Any]:
    if principal is None:
        from ..peer_context import current_peer

        principal = current_peer().principal
    kind = principal.get("kind")
    if kind in (None, "owner"):
        return {"kind": "owner"}
    return dict(principal)


def require_event_answers(peer: Any) -> None:
    from .api import _Reject

    if peer.answers:
        return
    raise _Reject(
        "gateway/interactions-forbidden",
        "remote event interactions require answer capability on this peer",
        {},
    )


def gate_remote_access(ctx: Any, principal: dict[str, Any], endpoint: str,
                       args: dict[str, Any]) -> None:
    from .api import _Reject

    principal = normalize_principal(principal)
    if principal.get("kind") == "owner":
        return
    resources = call_resources(endpoint, args)
    if resources is None:
        raise _Reject(
            "remote-access/denied",
            f"remote access: {endpoint}: access denied (resource-invalid)",
            {"action": endpoint, "reason": "resource-invalid"},
        )
    service = ctx.get("remoteAccess")
    if service is None:
        raise _Reject(
            "remote-access/denied",
            f"remote access: {endpoint}: access denied (no-allow)",
            {"action": endpoint, "reason": "no-allow"},
        )
    decision = service.decide({
        "principal": principal,
        "action": endpoint,
        "resources": resources,
        "args": args,
    })
    if decision.get("kind") == "allow":
        return
    reason = decision.get("reason", "no-allow")
    raise _Reject(
        "remote-access/denied",
        f"remote access: {endpoint}: access denied ({reason})",
        {"action": endpoint, "reason": reason},
    )