"""默认行动卡种类：官方插件启用 + 个性化页面创建。"""
from __future__ import annotations

import json
import os
from typing import Any

__all__ = [
    "register_default_kinds",
]


def _refused(reason: str) -> dict:
    return {"status": "refused", "reason": reason}


def _settled(decision: dict) -> dict:
    return {"status": "settled", "decision": decision}


def register_default_kinds(service) -> None:
    service.register_kind(_enable_official_plugin(service))
    service.register_kind(_create_personalized_page(service))


def _enable_official_plugin(service) -> dict:
    async def act(agent, proposal, verb, payload):
        name = (proposal.get("details") or {}).get("name")
        if not isinstance(name, str) or not name.strip():
            return _refused("unknown")
        manager = service.ctx.get("pluginManager")
        if manager is None:
            return _refused("unavailable")
        if verb == "approve":
            decision = {
                "cardId": proposal["cardId"],
                "action": proposal["action"],
                "phase": "approved",
                "data": {"name": name},
            }
            service.record(agent, decision)
            return _settled(decision)
        if verb != "enable":
            return _refused("unavailable")
        for row in manager.list_plugins():
            if row.get("patchId") == name or row.get("moduleName") == name:
                if "readOnlyReason" in row:
                    return _refused(row["readOnlyReason"])
                result = manager.set_plugin_enabled(row["entryId"], True)
                phase = "installed" if result.get("application") == "applied" else "failed"
                decision = {
                    "cardId": proposal["cardId"],
                    "action": proposal["action"],
                    "phase": phase,
                    "data": {"name": name, "result": result},
                }
                service.record(agent, decision)
                return _settled(decision)
        inspection = manager.inspect(f"python:{name}")
        if inspection.get("status") != "accepted":
            return _refused(inspection.get("problem") or "not-found")
        options = {"enabled": True, "expected": {"name": inspection["name"]}}
        if inspection.get("version"):
            options["expected"]["version"] = inspection["version"]
        result = manager.install_bundle(f"python:{name}", options)
        pending = result.get("pendingBuilds")
        if pending:
            decision = {
                "cardId": proposal["cardId"],
                "action": proposal["action"],
                "phase": "unconfirmed",
                "data": {"name": name, "pendingBuilds": pending},
            }
            service.record(agent, decision)
            return {"status": "unconfirmed", "decision": decision}
        phase = "installed" if result.get("application") == "applied" else "failed"
        decision = {
            "cardId": proposal["cardId"],
            "action": proposal["action"],
            "phase": phase,
            "data": {"name": name, "result": result},
        }
        service.record(agent, decision)
        return _settled(decision)

    return {
        "action": "enable_official_plugin",
        "verbs": {
            "enable": {"writes": True, "global": True},
            "approve": {"writes": False, "global": True},
        },
        "openPhases": ("approved", "unconfirmed"),
        "act": act,
    }


def _create_personalized_page(service) -> dict:
    slots = {"sidebar-right", "page", "sidebar-left"}

    def _root(agent) -> str | None:
        editor = service.ctx.get("configEditor")
        if editor is None:
            return None
        return getattr(editor, "_profile_dir", None)

    def _path(agent, card_id: str) -> str | None:
        root = _root(agent)
        if root is None:
            return None
        directory = os.path.join(root, "local-views")
        os.makedirs(directory, exist_ok=True)
        return os.path.join(directory, f"{card_id}.json")

    async def act(agent, proposal, verb, payload):
        location = (payload or {}).get("location") if isinstance(payload, dict) else None
        if verb == "create" and location not in slots:
            return _refused("unavailable")
        path = _path(agent, proposal["cardId"])
        if path is None:
            decision = {
                "cardId": proposal["cardId"],
                "action": proposal["action"],
                "phase": "failed",
                "data": {"reason": "creation-host-unavailable"},
            }
            service.record(agent, decision)
            return _settled(decision)
        if verb == "create":
            document = {
                "cardId": proposal["cardId"],
                "title": proposal["title"],
                "location": location,
                "details": proposal.get("details") or {},
            }
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(document, handle, ensure_ascii=False, indent=2)
            decision = {
                "cardId": proposal["cardId"],
                "action": proposal["action"],
                "phase": "installed",
                "data": {"location": location, "path": path},
            }
            service.record(agent, decision)
            return _settled(decision)
        if verb == "undo":
            if os.path.isfile(path):
                os.replace(path, path + ".removed")
            decision = {
                "cardId": proposal["cardId"],
                "action": proposal["action"],
                "phase": "removed",
                "data": {"path": path},
            }
            service.record(agent, decision)
            return _settled(decision)
        if verb == "restore":
            removed = path + ".removed"
            if os.path.isfile(removed):
                os.replace(removed, path)
            if not os.path.isfile(path):
                return _refused("unavailable")
            decision = {
                "cardId": proposal["cardId"],
                "action": proposal["action"],
                "phase": "installed",
                "data": {"path": path},
            }
            service.record(agent, decision)
            return _settled(decision)
        if verb == "cancel":
            decision = {
                "cardId": proposal["cardId"],
                "action": proposal["action"],
                "phase": "cancelled",
            }
            service.record(agent, decision)
            return _settled(decision)
        return _refused("unavailable")

    return {
        "action": "create_personalized_page",
        "verbs": {
            "create": {"writes": True, "global": True},
            "undo": {"writes": True, "global": True},
            "cancel": {"writes": False},
            "restore": {"writes": True, "global": True},
        },
        "openPhases": ("creating", "installing", "unconfirmed", "interrupted"),
        "act": act,
    }
