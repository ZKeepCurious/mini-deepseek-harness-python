"""action-cards Host 面（对齐 packages/interaction/action-cards）。"""
from __future__ import annotations

import json
from typing import Any

from ...core.scope import Context, Service
from ...core.session.message import create_message, text_block
from .kinds import register_default_kinds
from .projection import (
    STATUS_CLOSING,
    STATUS_PREAMBLE,
    action_card_projection,
)

__all__ = [
    "ActionCards",
    "install_action_cards",
]

DISMISS = "dismiss"


class ActionCards(Service):
    provide = "actionCards"

    def __init__(self, ctx: Context, config: dict | None = None):
        super().__init__(ctx, "actionCards")
        self._unregister_projection = None
        self._kinds: dict[str, dict] = {}
        self._retired: set[str] = set()
        self._actions: dict[str, Any] = {}
        self._enabled = True if config is None else bool(config.get("enabled", True))

    def start(self) -> None:
        registry = self.ctx.get("sessionProjections")
        if registry is None:
            raise RuntimeError("action-cards requires sessionProjections on ctx")
        self._unregister_projection = registry.register(action_card_projection)
        self.ctx.on("agent/pre-step", self._on_pre_step, prepend=True)
        register_default_kinds(self)

    def register_kind(self, kind: dict) -> None:
        action = kind["action"]
        if action in self._kinds:
            raise RuntimeError(f'action-cards: action "{action}" is already registered')
        self._kinds[action] = kind

    def record(self, agent: Any, decision: dict) -> None:
        """记录卡片决策（`action-cards/decision`）。"""
        for key in ("cardId", "action", "phase"):
            if not isinstance(decision.get(key), str) or not decision[key]:
                raise ValueError(f"action card decision missing {key}")
        if decision.get("phase") == "replaced":
            raise ValueError('action-cards: phase "replaced" is derived from the log')
        if (decision["action"] not in self._kinds
                and decision["action"] not in self._retired):
            raise ValueError(
                f'action-cards: cannot record a decision for unregistered action '
                f'"{decision["action"]}"')
        payload = {
            "cardId": decision["cardId"],
            "action": decision["action"],
            "phase": decision["phase"],
        }
        if isinstance(decision.get("data"), dict):
            payload["data"] = decision["data"]
        agent.session.append("action-cards/decision", payload)

    def view(self, session: Any) -> dict:
        registry = self.ctx.get("sessionProjections")
        if registry is None:
            return {"proposals": {}, "decisions": {}}
        state = registry.state_of(session, "actionCards")
        if state is None:
            return {"proposals": {}, "decisions": {}}
        return state["view"]

    def describe(self, agent: Any, card_id: str) -> dict | None:
        view = self.view(agent.session)
        return view["proposals"].get(card_id)

    async def act(self, agent: Any, card_id: str, verb: str,
                  payload: dict | None = None) -> dict:
        if not self._is_live_root(agent):
            return {"status": "refused", "reason": "not-live-root"}
        proposal = self.view(agent.session)["proposals"].get(card_id)
        if proposal is None:
            return {"status": "refused", "reason": "unknown"}
        kind = self._kinds.get(proposal["action"])
        key = json.dumps([getattr(agent, "id", None) or agent.session.session_id, card_id])
        existing = self._actions.get(key)
        if existing is not None:
            return await existing

        async def run():
            if verb == DISMISS:
                return await self._dismiss(agent, kind, proposal, payload)
            if kind is None or verb not in (kind.get("verbs") or {}):
                return {"status": "refused", "reason": "unavailable"}
            policy = kind["verbs"][verb]
            if policy.get("global") is True:
                access = self.ctx.get("remoteAccess")
                if access is not None and hasattr(access, "allows"):
                    if not access.allows({"kind": "global"}):
                        return {"status": "refused", "reason": "access-denied"}
            if policy.get("writes") is True:
                sandbox = self.ctx.get("sandboxPolicy")
                if sandbox is not None:
                    resolved = sandbox.resolve({"session": agent.session})
                    mode = resolved.get("mode") if isinstance(resolved, dict) else None
                    if mode == "read-only":
                        return {"status": "refused", "reason": "read-only"}
            return await kind["act"](agent, proposal, verb, payload)

        operation = run()
        self._actions[key] = operation
        try:
            return await operation
        finally:
            self._actions.pop(key, None)

    async def _dismiss(self, agent, kind, proposal, payload) -> dict:
        decision = self.view(agent.session)["decisions"].get(proposal["cardId"])
        open_phases = tuple(kind.get("openPhases") or ()) if kind else ()
        if decision is not None and (
                decision["phase"] == "dismissed"
                or (kind is not None and decision["phase"] not in open_phases)):
            return {"status": "settled", "decision": decision}
        dismissed = {
            "cardId": proposal["cardId"],
            "action": proposal["action"],
            "phase": "dismissed",
        }
        self.record(agent, dismissed)
        return {"status": "settled", "decision": dismissed}

    @staticmethod
    def _is_live_root(agent: Any) -> bool:
        session = getattr(agent, "session", None)
        if session is None:
            return False
        return session.meta.get("origin") != "subagent"

    async def _on_pre_step(self, payload: dict, next_fn) -> dict:
        decision = await next_fn()
        if not isinstance(decision, dict) or decision.get("kind") == "reject":
            return decision
        signal = payload.get("signal")
        if signal is not None and getattr(signal, "aborted", False):
            return decision
        agent = payload.get("agent")
        if agent is None:
            return decision
        registry = self.ctx.get("sessionProjections")
        if registry is None:
            return decision
        state = registry.state_of(agent.session, "actionCards")
        if state is None:
            return decision
        pending = state.get("pendingStatus") or {}
        if not pending:
            return decision
        receipts = [
            state["view"]["decisions"][card_id]
            for card_id in pending
            if card_id in state["view"]["decisions"]
        ]
        if not receipts:
            return decision
        through = max(pending.values())
        updates = []
        for receipt in receipts:
            proposal = state["view"]["proposals"].get(receipt["cardId"])
            item = {
                "action": receipt["action"],
                "cardId": receipt["cardId"],
                "phase": receipt["phase"],
                "title": proposal.get("title") if proposal else None,
            }
            if "data" in receipt:
                item["data"] = receipt["data"]
            updates.append(item)
        text = " ".join([STATUS_PREAMBLE, STATUS_CLOSING]) + "\n" + json.dumps(
            updates, ensure_ascii=False)
        notice = create_message(
            "user",
            [text_block(text)],
            {
                "kind": "action-cards",
                "through": through,
                "form": "notice",
                "summary": "Action card status updated",
            },
        )
        messages = list(decision.get("messages") or [])
        return {**decision, "messages": [*messages, notice]}


def install_action_cards(ctx: Context, config: dict | None = None) -> ActionCards:
    existing = ctx.get("actionCards")
    if existing is not None:
        return existing
    service = ActionCards(ctx, config)
    service.start()
    return service
