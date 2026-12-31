"""`dynamicCordisRunner/*` 薄 shim：转发到 `pluginRuntime`（SPR S1）。

无浏览器 Client 半边：`getClientCode` fail-closed；`hasClientHalf` 恒 false。
对齐 `packages/extensions/cordis-host-runner` Remote 面形状（学习归纳）。
"""
from __future__ import annotations

from typing import Any

from ..core.scope import Context, Service
from .plugin_runtime import (
    PROCESS_OPERATOR_SESSION_ID,
    PluginRuntimeFault,
)

__all__ = ["DynamicCordisRunnerShim", "install_dynamic_cordis_runner_shim"]


class DynamicCordisRunnerShim(Service):
    def __init__(self, ctx: Context):
        super().__init__(ctx, "dynamicCordisRunner")

    def _runtime(self):
        service = self.ctx.get("pluginRuntime")
        if service is None:
            raise PluginRuntimeFault(
                "gateway/invocation-unavailable",
                "plugin runtime is not installed",
                {},
            )
        return service

    def inventory(self) -> list[dict[str, Any]]:
        rows = self._runtime().inventory().get("rows") or []
        out: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            plugin_id = row.get("pluginId")
            package_id = row.get("packageId")
            if not isinstance(plugin_id, str) or not isinstance(package_id, str):
                continue
            agent_id = row.get("sessionId")
            if not isinstance(agent_id, str) or agent_id == "":
                agent_id = PROCESS_OPERATOR_SESSION_ID
            item: dict[str, Any] = {
                "pluginId": plugin_id,
                "agentId": agent_id,
                "packages": [{
                    "packageId": package_id,
                    "name": plugin_id,
                    "purpose": "",
                    "hasHostHalf": True,
                    "hasClientHalf": False,
                }],
            }
            run_id = row.get("runId")
            if isinstance(run_id, str) and run_id != "":
                item["activeRun"] = {
                    "pluginRunId": run_id,
                    "packageId": package_id,
                }
                item["currentPackageId"] = package_id
            out.append(item)
        return out

    def run_host_half(
        self,
        session_id: str,
        plugin_id: str,
        package_id: str | None,
        mode: str,
        _request_id: str | None,
        _approve_future_versions: bool,
    ) -> dict[str, Any]:
        runtime = self._runtime()
        payload: dict[str, Any] = {
            "sessionId": session_id,
            "pluginId": plugin_id,
            "mode": mode if mode in ("run", "replace") else "run",
        }
        if isinstance(package_id, str) and package_id != "":
            payload["packageId"] = package_id
        try:
            activated = runtime.activate(payload)
        except PluginRuntimeFault as error:
            return {"ok": False, "message": str(error), "code": error.code}
        run_id = activated["runId"]
        resolved_package = package_id or activated.get("surface", {}).get("packageId")
        if not isinstance(resolved_package, str):
            resolved_package = plugin_id
        return {
            "ok": True,
            "pluginId": plugin_id,
            "packageId": resolved_package,
            "pluginRunId": run_id,
            "waitingFor": [],
            "startedHere": True,
        }

    def get_client_code(self, _session_id: str, _plugin_id: str, _plugin_run_id: str) -> None:
        raise PluginRuntimeFault(
            "plugin-runtime/no-client-half",
            "this deployment has no Cordis browser client half",
            {},
        )

    def invoke(
        self,
        plugin_id: str,
        plugin_run_id: str,
        method: str,
        args: Any,
    ) -> dict[str, Any]:
        runtime = self._runtime()
        try:
            status = runtime.status({"runId": plugin_run_id})
        except PluginRuntimeFault:
            return {
                "ok": False,
                "code": "plugin-not-running",
                "message": f'dynamic plugin "{plugin_id}" is not running',
            }
        if status.get("pluginId") != plugin_id:
            return {
                "ok": False,
                "code": "stale-run",
                "message": f'activation "{plugin_run_id}" is no longer active',
            }
        generation = status.get("generation")
        if not isinstance(generation, int):
            return {
                "ok": False,
                "code": "plugin-not-running",
                "message": f'dynamic plugin "{plugin_id}" is not running',
            }
        operation_id = method if method.startswith("service:") else f"service:{method}"
        payload = args if isinstance(args, dict) else {}
        try:
            result = runtime.invoke({
                "runId": plugin_run_id,
                "generation": generation,
                "operationId": operation_id,
                "input": payload,
            })
        except PluginRuntimeFault as error:
            if error.code == "plugin-runtime/stale-generation":
                return {
                    "ok": False,
                    "code": "stale-run",
                    "message": str(error),
                }
            if error.code in (
                "plugin-runtime/not-found",
                "plugin-runtime/not-active",
            ):
                return {
                    "ok": False,
                    "code": "plugin-not-running",
                    "message": str(error),
                }
            return {"ok": False, "code": "handler-error", "message": str(error)}
        if result.get("ok"):
            return {"ok": True, "value": result.get("value")}
        return {
            "ok": False,
            "code": "handler-error",
            "message": "invoke failed",
        }

    def stop_from_panel(self, session_id: str, plugin_id: str) -> dict[str, Any]:
        runtime = self._runtime()
        try:
            status = runtime.status({"pluginId": plugin_id})
        except PluginRuntimeFault:
            return {
                "ok": False,
                "reason": "plugin-missing",
                "message": f'dynamic plugin "{plugin_id}" does not exist',
            }
        run_id = status.get("runId")
        if not isinstance(run_id, str) or status.get("status") != "running":
            return {
                "ok": False,
                "reason": "not-running",
                "message": f'dynamic plugin "{plugin_id}" is not running',
            }
        if status.get("sessionId") not in (None, session_id, PROCESS_OPERATOR_SESSION_ID):
            return {
                "ok": False,
                "reason": "plugin-missing",
                "message": f'dynamic plugin "{plugin_id}" does not exist',
            }
        runtime.deactivate({"runId": run_id})
        return {"ok": True}

    def undefine_from_panel(self, session_id: str, plugin_id: str) -> dict[str, Any]:
        runtime = self._runtime()
        try:
            runtime.undefine({"pluginId": plugin_id})
        except PluginRuntimeFault as error:
            if error.code == "plugin-runtime/not-found":
                return {
                    "ok": False,
                    "reason": "plugin-missing",
                    "message": str(error),
                }
            raise
        return {"ok": True, "wasRunning": False}

    def sync_inspect_manifest(self, _providers: list) -> None:
        return None

    def resolve_inspect_query(
        self,
        _agent_id: str,
        _request_id: str,
        _resolution: dict,
    ) -> dict[str, Any]:
        return {"accepted": False}

    def resolve_request_run(self, _request_id: str, _resolution: dict) -> dict[str, Any]:
        return {"accepted": False}

    def settle_user_run(
        self,
        session_id: str,
        plugin_id: str,
        resolution: dict,
    ) -> dict[str, Any]:
        if isinstance(resolution, dict) and resolution.get("ok") is False:
            return {
                "ok": False,
                "reason": resolution.get("reason", "client-refused"),
                "message": resolution.get("message", "client half refused"),
            }
        try:
            status = self._runtime().status({"pluginId": plugin_id})
        except PluginRuntimeFault:
            return {
                "ok": False,
                "reason": "plugin-missing",
                "message": f'dynamic plugin "{plugin_id}" does not exist',
            }
        if status.get("status") == "running":
            return {
                "ok": True,
                "status": "running",
                "pluginId": plugin_id,
                "packageId": status.get("packageId", plugin_id),
                "pluginRunId": status.get("runId"),
                "mode": "run",
                "waitingFor": [],
            }
        host = self.run_host_half(
            session_id, plugin_id, None, "run", None, False)
        if not host.get("ok"):
            return {
                "ok": False,
                "reason": "host-half-failed",
                "message": host.get("message", "host activation failed"),
            }
        return {
            "ok": True,
            "status": "running",
            "pluginId": plugin_id,
            "packageId": host["packageId"],
            "pluginRunId": host["pluginRunId"],
            "mode": "run",
            "waitingFor": [],
        }

    def report_render_failure(
        self,
        _session_id: str,
        _plugin_id: str,
        _plugin_run_id: str,
        _failure: dict,
    ) -> None:
        return None

    def report_client_guard_failure(
        self,
        _session_id: str,
        _plugin_id: str,
        _plugin_run_id: str,
        _failure: dict,
    ) -> None:
        return None


def install_dynamic_cordis_runner_shim(ctx: Context) -> DynamicCordisRunnerShim:
    existing = ctx.get("dynamicCordisRunner")
    if existing is not None:
        return existing
    return DynamicCordisRunnerShim(ctx)