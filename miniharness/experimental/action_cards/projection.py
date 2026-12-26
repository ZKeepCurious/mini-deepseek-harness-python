"""actionCards 会话投影（对齐 packages/interaction/action-cards/src/projection.ts）。

首个有效 `action-card` 围栏成为该回合卡片，id 取 assistant 消息 id。不读推理区，
不回写旧卡 `replaced`。分叉继承前缀与子代理会话不产生提案。
"""
from __future__ import annotations

import json
from typing import Any

from ...core.session.json import thaw
from ...core.session.plugin_record import plugin_record_of
from ...session_projection import ProjectionDefinition
from .fence import action_card_fences

PLUGIN_DECISION = "plugin:action-cards/decision"

STATUS_PREAMBLE = (
    "Latest status of action cards from user actions and background work. "
    "These are status facts, not a request to start or retry work. Use these receipts "
    "instead of the earlier proposal when describing progress."
)
STATUS_CLOSING = "Continue with the user’s current request."


def _init_state(header: dict, inherited_event_count: int) -> dict:
    return {
        "inheritedEventCount": inherited_event_count,
        "offers": header.get("origin") != "subagent",
        "view": {"proposals": {}, "decisions": {}},
        "admittedTurn": None,
        "pendingStatus": {},
    }


def _parsed_json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _card_fields(message: dict) -> dict | None:
    for block in message.get("content") or []:
        if not isinstance(block, dict) or block.get("type") != "text":
            continue
        text = block.get("text")
        if not isinstance(text, str):
            continue
        for fence in action_card_fences(text):
            raw = _parsed_json(fence)
            if not isinstance(raw, dict):
                continue
            action = raw.get("action")
            title = raw.get("title")
            brief = raw.get("brief")
            details = raw.get("details")
            if not isinstance(action, str) or not action:
                continue
            if not isinstance(title, str) or not title.strip():
                continue
            if not isinstance(brief, str) or not brief.strip():
                continue
            if details is None:
                details = {}
            if not isinstance(details, dict):
                continue
            return {
                "action": action,
                "title": title.strip(),
                "brief": brief.strip(),
                "details": details,
            }
    return None


def _decided(state: dict, data: Any, seq: int) -> dict:
    if not isinstance(data, dict):
        return state
    card_id = data.get("cardId") or data.get("callId")
    action = data.get("action")
    phase = data.get("phase")
    if not isinstance(card_id, str) or not card_id:
        return state
    if not isinstance(action, str) or not action:
        return state
    if not isinstance(phase, str) or not phase:
        return state
    decision = {"cardId": card_id, "action": action, "phase": phase}
    extra = data.get("data")
    if isinstance(extra, dict):
        decision["data"] = extra
    return {
        **state,
        "view": {
            **state["view"],
            "decisions": {**state["view"]["decisions"], card_id: decision},
        },
        "pendingStatus": {**state["pendingStatus"], card_id: seq},
    }


def _apply(state: dict, event: dict) -> dict:
    seq = event.get("seq", -1)
    if seq < state["inheritedEventCount"]:
        return state
    event_type = event.get("type")
    data = thaw(event.get("data") or {})
    if event_type == "user/message":
        source = data.get("source") if isinstance(data, dict) else None
        if not isinstance(source, dict) or source.get("kind") != "action-cards":
            return state
        through = source.get("through")
        pending = {
            key: value for key, value in state["pendingStatus"].items()
            if value > through
        }
        return {**state, "pendingStatus": pending}
    if event_type == "assistant/message":
        if not state["offers"] or data.get("interrupted") is True:
            return state
        turn = data.get("turn")
        if state["admittedTurn"] == turn:
            return state
        message = data.get("message") or {}
        if not isinstance(message, dict):
            return state
        fields = _card_fields(message)
        if fields is None:
            return state
        card_id = message.get("id")
        if not isinstance(card_id, str) or not card_id:
            return state
        proposal = {"cardId": card_id, "turn": turn, **fields}
        return {
            **state,
            "admittedTurn": turn,
            "view": {
                **state["view"],
                "proposals": {**state["view"]["proposals"], card_id: proposal},
            },
        }
    if event_type == "action-cards/decision":
        return _decided(state, data, seq)
    record = plugin_record_of(event)
    if record is None or record["type"] != PLUGIN_DECISION:
        return state
    return _decided(state, thaw(record["data"]), seq)


def action_cards_view(state: dict) -> dict:
    return state["view"]


action_card_projection = ProjectionDefinition(
    "actionCards",
    init=_init_state,
    apply=_apply,
    state_version=4,
    view=action_cards_view,
)
