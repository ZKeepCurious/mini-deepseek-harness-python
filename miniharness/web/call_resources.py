"""非 owner `remoteAccess.decide` 用的资源解析（对齐 gateway `callResources` 子集）。

mini 无 Typert registry：按 endpoint + 已校验的 `args` 字典显式推导 touched
resources；无法识别必需身份时返回 None（gateway 折 `resource-invalid`）。
"""
from __future__ import annotations

from typing import Any

__all__ = ["call_resources"]

_GLOBAL = frozenset({
    "session/list",
    "session/search",
    "session/create",
    "session/selectModel",
    "models/catalog",
    "models/initializeDefaultModel",
    "pluginInventory/list",
    "pluginRuntime/inventory",
    "pluginRuntime/define",
    "pluginRuntime/undefine",
    "pluginRuntime/activate",
    "pluginRuntime/deactivate",
    "pluginRuntime/invoke",
    "pluginRuntime/status",
    "dynamicCordisRunner/inventory",
    "dynamicCordisRunner/syncInspectManifest",
    "dynamicCordisRunner/resolveRequestRun",
    "pluginManager/listPlugins",
    "pluginManager/setPluginEnabled",
    "pluginMarket/listIndexes",
    "pluginMarket/setIndexes",
    "pluginMarket/search",
    "pluginMarket/readEntryDetail",
    "pluginRegistryProbe/fastest",
    "workspace/create",
    "workspace/initializeDefault",
    "workspace/insertBefore",
    "settings/describe",
    "settings/update",
    "settings/replace",
    "settings/mutate",
    "settings/openSettingsDocument",
    "credentials/describe",
    "credentials/set",
    "credentials/unset",
    "llm/listProviders",
    "llm/listConfigurableProviders",
    "llm/discoverModels",
    "directoryPicker/list",
    "directoryPicker/createDirectory",
    "directoryPicker/pick",
    "permissionPresets/catalog",
    "agentPresets/list",
    "agentPresets/read",
    "agentPresets/select",
    "schedule/list",
    "schedule/catalog",
    "schedule/history",
    "schedule/create",
    "schedule/view",
    "schedule/run",
    "schedule/edit",
    "schedule/deleteInactive",
    "schedule/deliveryLimits",
    "account/getState",
    "account/getProfile",
    "account/getBalance",
    "account/getUnnotifiedBonuses",
    "account/ackBonusNotified",
    "account/hasRunningAccountTasks",
    "account/startSignIn",
    "account/cancelSignIn",
    "account/signOut",
    "remoteAccess/follow",
    "connect/establish",
    "$events",
})

_SESSION_KEYS = ("sessionId", "agentId", "workspaceFileScopeId")
_WORKSPACE_KEYS = ("workspaceId",)


def _non_empty_str(value: Any) -> str | None:
    return value if isinstance(value, str) and value != "" else None


def call_resources(endpoint: str, args: dict[str, Any]) -> list[dict] | None:
    if endpoint in _GLOBAL:
        return [{"kind": "global"}]
    resources: list[dict] = []
    workspace_id = None
    for key in _WORKSPACE_KEYS:
        workspace_id = _non_empty_str(args.get(key))
        if workspace_id is not None:
            resources.append({"kind": "workspace", "id": workspace_id})
            break
    session_id = None
    address = args.get("address")
    if isinstance(address, dict) and address.get("kind") in ("session", "subagent"):
        if address.get("kind") == "session":
            session_id = _non_empty_str(address.get("sessionId"))
        else:
            session_id = _non_empty_str(address.get("childSessionId"))
    if session_id is None:
        for key in _SESSION_KEYS:
            session_id = _non_empty_str(args.get(key))
            if session_id is not None:
                break
    nested = args.get("request")
    if session_id is None and isinstance(nested, dict):
        session_id = _non_empty_str(nested.get("sessionId"))
    if session_id is not None:
        resources.append({"kind": "session", "id": session_id})
    if resources:
        return resources
    if endpoint in (
            "workspace/checkResources",
            "workspace/updateEnvironment",
            "desktopFiles/canOpen",
            "desktopFiles/applications",
    ):
        return [{"kind": "global"}]
    if endpoint.startswith(("session/", "terminal/", "fileUploads/", "fileReferences/",
                            "commands/", "goals/", "userQuestions/", "sessionFeedback/",
                            "messageFeedback/", "workspaceFiles/", "job/")):
        return None
    if endpoint.startswith("desktopFiles/"):
        return [{"kind": "global"}]
    if endpoint.startswith("workspace/"):
        return None
    return [{"kind": "global"}]