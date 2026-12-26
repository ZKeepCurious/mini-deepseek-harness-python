from __future__ import annotations

import re
from typing import Any

DEFAULT_RULES = [
    {"id": "copy", "name": "Copy fixes", "enabled": True, "instruction": "copy"},
    {"id": "visual", "name": "Visual fixes", "enabled": True, "instruction": "visual"},
]

WORKTREE_NAME = re.compile(r"^[a-z]+(?:-[a-z0-9]+){0,3}$")


def default_settings() -> dict[str, Any]:
    return {"policy": {"rules": [dict(rule) for rule in DEFAULT_RULES], "sources": {}}, "eval": {"mode": "auto"}}


def direction_allowed(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    return (
        value.get("implementation_requested") is True
        and value.get("target_basis") != "undetermined"
        and not value.get("requires_design_decision")
    )


def validate_assessment(data: dict[str, Any]) -> dict[str, Any]:
    decision = data.get("decision")
    if decision not in ("accept", "ignore", "unavailable"):
        raise ValueError("decision")
    direction = data["direction"]
    if not isinstance(direction, dict):
        raise ValueError("direction")
    title = data.get("title")
    if not isinstance(title, str) or not title:
        raise ValueError("title")
    if "ticket_id" in data:
        raise ValueError("ticket_id")
    assessments = data.get("rule_assessments")
    if not isinstance(assessments, list):
        raise ValueError("rule_assessments")
    ids = {item.get("rule_id") for item in assessments if isinstance(item, dict)}
    if len(ids) != len(assessments):
        raise ValueError("duplicate rules")
    if decision == "accept" and direction_allowed(direction):
        matched = any(item.get("matched") for item in assessments if isinstance(item, dict))
        if matched and not data.get("worktree_name"):
            raise ValueError("worktree_name required")
        name = data.get("worktree_name")
        if name is not None and (not isinstance(name, str) or len(name) > 32 or not WORKTREE_NAME.match(name)):
            raise ValueError("worktree_name format")
    return data


def assessment_outcome(assessment: dict[str, Any], settings: dict[str, Any], strength: str) -> dict[str, Any]:
    enabled = [rule for rule in settings.get("policy", {}).get("rules", []) if rule.get("enabled")]
    judged = assessment.get("rule_assessments") or []
    ids = {item["rule_id"] for item in judged}
    if len(judged) != len(enabled) or len(ids) != len(judged) or any(rule["id"] not in ids for rule in enabled):
        raise RuntimeError(
            "Exactly one assessment for every enabled rule is required; disabled, unknown or missing rule IDs are not allowed"
        )
    matches = [{"rule_id": item["rule_id"], "reason": item["reason"]} for item in judged if item.get("matched")]
    evidence = {"intent_evidence": assessment["intent_evidence"]} if assessment.get("intent_evidence") else {}
    audit = {
        "matches": matches,
        "rule_assessments": judged,
        "direction": assessment.get("direction"),
        **evidence,
    }
    if assessment["decision"] != "accept":
        return {"kind": assessment["decision"], "reason": assessment["reason"], "audit": audit}
    if not direction_allowed(assessment.get("direction")):
        return {"kind": "ignore", "audit": audit, "reason": {"code": "directionUnsettled"}}
    if not matches:
        return {"kind": "ignore", "audit": audit, "reason": {"code": "noRuleMatched"}}
    if not assessment.get("intent_evidence"):
        raise RuntimeError("Acceptance requires intent_evidence")
    if strength == "inferred" and settings.get("eval", {}).get("mode") != "auto":
        return {
            "kind": "ignore",
            "audit": {
                **audit,
                "would_accept": True,
                "proposal": {
                    "title": assessment["title"],
                    "scope": assessment["scope"],
                    "worktree_name": assessment.get("worktree_name"),
                },
            },
            "reason": {"code": "observed", "values": {"text": assessment["reason"]}},
        }
    outcome: dict[str, Any] = {
        "kind": "accept",
        "title": assessment["title"],
        "scope": assessment["scope"],
        "reason": assessment["reason"],
        "rules": [match["rule_id"] for match in matches],
        "audit": audit,
    }
    if assessment.get("acknowledgement"):
        outcome["acknowledgement"] = assessment["acknowledgement"]
    if assessment.get("worktree_name"):
        outcome["name"] = assessment["worktree_name"]
    return outcome


MAIN_ADMISSION_POLICY_STUB = "(admission policy loaded from prompts/admission.md)"