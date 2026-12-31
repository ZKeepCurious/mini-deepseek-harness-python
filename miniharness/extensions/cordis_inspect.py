"""Cordis 运行时只读 inspect 注册表（对齐 cordis-host-runner `cordisInspect` 子集）。"""
from __future__ import annotations

from typing import Any

from ..core.scope import Context, Service
from ..core.version import __version__
from .plugin_runtime import PluginRuntimeFault

__all__ = ["CordisInspectError", "CordisInspectService", "install_cordis_inspect"]

_EMPTY_INPUT = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}

_PLUGIN_RUNTIME_INPUT = {
    "type": "object",
    "properties": {
        "pluginId": {"type": "string", "description": "Installed or dynamic plugin id."},
        "runId": {"type": "string", "description": "Active run id for status."},
    },
    "additionalProperties": False,
}


class CordisInspectError(Exception):
    def __init__(self, message: str, code: str = "INSPECT_PROVIDER_NOT_FOUND"):
        super().__init__(message)
        self.code = code


class CordisInspectService(Service):
    def __init__(self, ctx: Context):
        super().__init__(ctx, "cordisInspect")
        self._host_providers: dict[str, dict[str, Any]] = {
            "PluginRuntime": {
                "id": "PluginRuntime",
                "description": (
                    "Server plugin runtime (SPR): installed bundles and session-scoped dynamic plugins."
                ),
                "methods": [
                    {
                        "name": "inventory",
                        "description": "List SPR inventory rows for the requesting session.",
                        "inputSchema": _EMPTY_INPUT,
                        "outputSchema": {"description": "pluginRuntime/inventory rows[]"},
                    },
                    {
                        "name": "status",
                        "description": "Resolve status by pluginId or runId.",
                        "inputSchema": _PLUGIN_RUNTIME_INPUT,
                        "outputSchema": {"description": "pluginRuntime/status payload"},
                    },
                ],
            },
            "Runtime": {
                "id": "Runtime",
                "description": "Running mini harness version.",
                "methods": [
                    {
                        "name": "getVersion",
                        "description": "Return the running Python mini harness version string.",
                        "inputSchema": _EMPTY_INPUT,
                        "outputSchema": {"description": "{ version }"},
                    },
                ],
            },
        }

    def list(self) -> list[dict[str, Any]]:
        host = [
            {"platform": "host", **manifest, "methods": list(manifest["methods"])}
            for manifest in self._host_providers.values()
        ]
        return host

    def query(
        self,
        platform: str,
        provider_id: str,
        method_name: str,
        input_value: Any,
        agent: Any,
        _signal: Any = None,
    ) -> Any:
        if platform == "client":
            raise CordisInspectError(
                "Client inspect queries require a connected Harness page (not available in this deployment).",
                "INSPECT_CLIENT_UNAVAILABLE",
            )
        if platform != "host":
            raise CordisInspectError(f"unknown inspect platform {platform!r}", "INSPECT_INVALID_INPUT")
        if provider_id not in self._host_providers:
            raise CordisInspectError(
                f'Host Cordis inspect provider "{provider_id}" is not registered',
                "INSPECT_PROVIDER_NOT_FOUND",
            )
        manifest = self._host_providers[provider_id]
        method_names = {item["name"] for item in manifest["methods"]}
        if method_name not in method_names:
            raise CordisInspectError(
                f'unknown method "{method_name}" on provider "{provider_id}"',
                "INSPECT_METHOD_NOT_FOUND",
            )
        if provider_id == "Runtime" and method_name == "getVersion":
            return {"version": __version__}
        runtime = self.ctx.get("pluginRuntime")
        if runtime is None:
            raise CordisInspectError("plugin runtime is not installed", "INSPECT_PROVIDER_NOT_FOUND")
        if agent is None:
            raise CordisInspectError(
                "Cordis inspection requires an Agent-backed session",
                "INSPECT_INVALID_INPUT",
            )
        session_id = getattr(getattr(agent, "session", None), "session_id", None)
        if not isinstance(session_id, str) or session_id == "":
            raise CordisInspectError(
                "Cordis inspection requires an Agent-backed session",
                "INSPECT_INVALID_INPUT",
            )
        payload = input_value if isinstance(input_value, dict) else {}
        if method_name == "inventory":
            return runtime.inventory(session_id)
        if method_name == "status":
            status_request: dict[str, Any] = {}
            plugin_id = payload.get("pluginId")
            run_id = payload.get("runId")
            if isinstance(plugin_id, str) and plugin_id != "":
                status_request["pluginId"] = plugin_id
            elif isinstance(run_id, str) and run_id != "":
                status_request["runId"] = run_id
            else:
                raise CordisInspectError(
                    "status inspect requires pluginId or runId",
                    "INSPECT_INVALID_INPUT",
                )
            try:
                return runtime.status(status_request)
            except PluginRuntimeFault as error:
                raise CordisInspectError(str(error), "INSPECT_PROVIDER_FAILURE") from error
        raise CordisInspectError(
            f'Host Cordis inspect provider "{provider_id}" has no handler for "{method_name}"',
            "INSPECT_METHOD_NOT_FOUND",
        )


def install_cordis_inspect(ctx: Context) -> CordisInspectService:
    existing = ctx.get("cordisInspect")
    if existing is not None:
        return existing
    return CordisInspectService(ctx)