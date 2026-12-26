"""Host 方法级访问控制（对齐 packages/api/remote-access）。

owner-only 部署下行为与无注册 policy 的上游一致；`register_policy` /
`decide` / `allows` / `follow` 供 Gateway 非 owner 门控与快照流。
"""
from __future__ import annotations

import asyncio
import threading
from typing import Any, Callable

from ..core.scope import Context, Service
from ..invocation_context import current_invocation

__all__ = [
    "RemoteAccessService",
    "install_remote_access",
]

FOLLOW_ACTION = "remoteAccess/follow"
_ALLOW = {"kind": "allow"}
_NO_ALLOW = {"kind": "deny", "reason": "no-allow"}
_POLICY_FAILED = {"kind": "deny", "reason": "policy-failed"}


def _same_resource(left: dict, right: dict) -> bool:
    return left.get("kind") == right.get("kind") and left.get("id") == right.get("id")


def _same_actions(left: list[str], right: list[str]) -> bool:
    return len(left) == len(right) and all(a == b for a, b in zip(left, right))


class _AccessFollower:
    def __init__(self):
        self._wake = asyncio.Event()

    def notify(self) -> None:
        self._wake.set()

    async def changed(self, signal: Any) -> bool:
        if RemoteAccessService._aborted(signal):
            return False
        self._wake.clear()
        wait_change = asyncio.create_task(self._wake.wait())
        wait_abort = asyncio.create_task(self._wait_abort(signal))
        done, pending = await asyncio.wait(
            [wait_change, wait_abort], return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        return not RemoteAccessService._aborted(signal) and wait_change in done

    @staticmethod
    async def _wait_abort(signal: Any) -> None:
        while not RemoteAccessService._aborted(signal):
            await asyncio.sleep(0.05)


class RemoteAccessService(Service):
    """ctx.remoteAccess：decide / allows / snapshot / follow 流。"""

    provide = "remoteAccess"

    def __init__(self, ctx: Context):
        super().__init__(ctx)
        self._lock = threading.Lock()
        self._policies: dict[str, Any] = {}
        self._reported: set[str] = set()
        self._followers: set[_AccessFollower] = set()

    def register_policy(self, kind: str, policy: Any) -> Callable[[], None]:
        if kind == "owner":
            raise ValueError("remote access: cannot register a policy for owner")
        with self._lock:
            if kind in self._policies:
                raise ValueError(f"remote access: principal kind {kind!r} already has a policy")
            self._policies[kind] = policy
        self.invalidate()
        def dispose() -> None:
            with self._lock:
                self._policies.pop(kind, None)
            self.invalidate()
        return dispose

    def invalidate(self, _principal: dict | None = None) -> None:
        with self._lock:
            self._reported.clear()
        for follower in list(self._followers):
            follower.notify()

    def decide(self, request: dict) -> dict:
        principal = request.get("principal") or {}
        action = request.get("action")
        if principal.get("kind") in (None, "owner") or action == FOLLOW_ACTION:
            return dict(_ALLOW)
        kind = principal.get("kind")
        entry = self._policies.get(kind)
        if entry is None:
            return dict(_NO_ALLOW)
        bindings = self._bindings_of(entry, kind, principal, action)
        if bindings is None:
            return dict(_POLICY_FAILED)
        for resource in request.get("resources") or []:
            evaluation = self._evaluate(entry, kind, bindings, action, resource,
                                        request.get("args"))
            if evaluation == "allow":
                continue
            if evaluation == "failed":
                return dict(_POLICY_FAILED)
            if isinstance(evaluation, dict):
                return evaluation
            if evaluation == "refuse":
                return self._explain(entry, kind, request)
        return dict(_ALLOW)

    def allows(self, resource: dict) -> bool:
        invocation = current_invocation()
        if invocation is None:
            return True
        principal = invocation.principal
        if principal.get("kind") in (None, "owner"):
            return True
        action = invocation.endpoint
        entry = self._policies.get(principal.get("kind"))
        if entry is None:
            return False
        bindings = self._bindings_of(entry, principal.get("kind"), principal, action)
        if bindings is None:
            return False
        return self._evaluate(entry, principal.get("kind"), bindings, action,
                              resource, None) == "allow"

    def snapshot_for(self, principal: dict | None = None) -> dict:
        if principal is None or principal.get("kind") in (None, "owner"):
            return {"type": "baseline", "owner": True}
        return {"type": "baseline", "owner": False,
                "grants": self._grants_for(principal)}

    async def follow(self, signal: Any, principal: dict | None = None) -> Any:
        principal = principal or {"kind": "owner"}
        if principal.get("kind") in (None, "owner"):
            yield self.snapshot_for(principal)
            while not self._aborted(signal):
                await asyncio.sleep(0.25)
            return
        follower = _AccessFollower()
        self._followers.add(follower)
        try:
            sent = self._grants_for(principal)
            yield {"type": "baseline", "owner": False, "grants": sent}
            while await follower.changed(signal):
                if self._aborted(signal):
                    return
                nxt = self._grants_for(principal)
                previous = sent
                sent = nxt
                for grant in nxt:
                    before = next(
                        (other for other in previous if _same_resource(other["resource"],
                                                                      grant["resource"])),
                        None)
                    if before is None or not _same_actions(before["actions"], grant["actions"]):
                        yield {"type": "upsert", "grant": grant}
                for grant in previous:
                    if not any(_same_resource(other["resource"], grant["resource"])
                               for other in nxt):
                        yield {"type": "remove", "resource": grant["resource"]}
        finally:
            self._followers.discard(follower)

    def _bindings_of(self, entry: Any, kind: str, principal: dict,
                     purpose: str) -> list[dict] | None:
        try:
            bindings_fn = entry.bindings if hasattr(entry, "bindings") else entry["bindings"]
            return list(bindings_fn(principal))
        except Exception as error:  # noqa: BLE001
            self._report(kind, f"list bindings for {purpose}", error)
            return None

    def _evaluate(self, entry: Any, kind: str, bindings: list[dict], action: str,
                    resource: dict, args: dict | None) -> str | dict:
        refusal: dict | None = None
        for binding in bindings:
            if not _same_resource(binding["resource"], resource):
                continue
            role = binding.get("role") or {}
            actions = role.get("actions") or []
            if action not in actions:
                continue
            condition = binding.get("condition")
            if condition is None:
                return "allow"
            try:
                decision = condition(
                    {"action": action, "resource": resource}
                    if args is None else
                    {"action": action, "resource": resource, "args": args})
            except Exception as error:  # noqa: BLE001
                self._report(kind, f"evaluate a condition for {action}", error)
                return "failed"
            if decision.get("kind") == "allow":
                return "allow"
            refusal = refusal or decision
        if refusal is not None:
            return refusal
        return "refuse"

    def _explain(self, entry: Any, kind: str, request: dict) -> dict:
        explain = getattr(entry, "explain", None) or entry.get("explain")
        if explain is None:
            return dict(_NO_ALLOW)
        try:
            reason = explain(request)
        except Exception as error:  # noqa: BLE001
            self._report(kind, f"explain a refusal of {request.get('action')}", error)
            return dict(_POLICY_FAILED)
        if reason is None:
            return dict(_NO_ALLOW)
        return {"kind": "deny", "reason": reason}

    def _grants_for(self, principal: dict) -> list[dict]:
        entry = self._policies.get(principal.get("kind"))
        if entry is None:
            return []
        bindings = self._bindings_of(entry, principal.get("kind"), principal, "a snapshot")
        if bindings is None:
            return []
        grants: list[dict] = []
        seen: list[dict] = []
        for binding in bindings:
            resource = binding["resource"]
            if any(_same_resource(other, resource) for other in seen):
                continue
            seen.append(resource)
            candidates: set[str] = set()
            for row in bindings:
                if not _same_resource(row["resource"], resource):
                    continue
                for action in (row.get("role") or {}).get("actions") or []:
                    if not str(action).startswith("event:"):
                        candidates.add(action)
            allowed = sorted(
                action for action in candidates
                if self._evaluate(entry, principal.get("kind"), bindings, action,
                                  resource, None) == "allow")
            if allowed:
                grants.append({"resource": resource, "actions": allowed})
        return grants

    def _report(self, kind: str, action: str, error: Exception) -> None:
        with self._lock:
            if kind in self._reported:
                return
            self._reported.add(kind)
        logger = self.ctx.get("logger")
        if logger is not None:
            logger.warn(
                "remote access: the %r policy failed to %s; further failures suppressed "
                "until invalidate",
                kind, action)
            logger.warn("%s", error)

    @staticmethod
    def _aborted(signal: Any) -> bool:
        if signal is None:
            return False
        aborted = getattr(signal, "aborted", None)
        if callable(aborted):
            return bool(aborted())
        if hasattr(signal, "is_set"):
            return signal.is_set()
        return False


def install_remote_access(ctx: Context) -> RemoteAccessService:
    existing = ctx.get("remoteAccess")
    if existing is not None:
        return existing
    return RemoteAccessService(ctx)