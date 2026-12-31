"""服务端插件运行时（SPR）：installed + dynamic 的统一 activate/invoke 面。"""

from __future__ import annotations

import importlib.util
import logging
import sys
from dataclasses import dataclass, field
from typing import Any, Callable

from ..boot.plugin_install import load_plugin_manifest, parse_runtime_policy
from ..core.scope import Context, Service
from .dynamic import DynamicPluginRegistry

__all__ = [
    "PluginRuntimeFault",
    "PluginRuntimeService",
    "PROCESS_OPERATOR_SESSION_ID",
    "install_plugin_runtime",
]

# process 级 eager activate 的审计占位 sessionId（无 live 会话绑定）。
PROCESS_OPERATOR_SESSION_ID = "__plugin-runtime-process__"

_LOG = logging.getLogger(__name__)


class PluginRuntimeFault(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


@dataclass
class _RunRecord:
    run_id: str
    generation: int
    plugin_id: str
    package_id: str
    kind: str
    anchor: str
    session_id: str | None
    scope: Context | None
    status: str
    borrowed: bool = False
    provides: list[str] = field(default_factory=list)
    operations: list[dict[str, Any]] = field(default_factory=list)


def _import_apply(directory: str, module_name: str) -> Callable[..., None]:
    if directory not in sys.path:
        sys.path.insert(0, directory)
    spec = importlib.util.find_spec(module_name)
    if spec is None or spec.origin is None:
        raise PluginRuntimeFault(
            "plugin-runtime/invalid-artifact",
            f"cannot import module {module_name!r}",
            {},
        )
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(module_name, module)
    loader = spec.loader
    if loader is None:
        raise PluginRuntimeFault(
            "plugin-runtime/invalid-artifact",
            f"module {module_name!r} has no loader",
            {},
        )
    loader.exec_module(module)
    apply = getattr(module, "apply", None)
    if not callable(apply):
        raise PluginRuntimeFault(
            "plugin-runtime/invalid-artifact",
            f"module {module_name!r} has no apply(ctx)",
            {},
        )
    return apply


def _build_surface(record: _RunRecord) -> dict[str, Any]:
    ops: list[dict[str, Any]] = []
    for key in record.provides:
        ops.append({
            "id": f"service:{key}",
            "kind": "service",
            "serviceKey": key,
        })
    record.operations = ops
    return {
        "runId": record.run_id,
        "generation": record.generation,
        "provides": {
            "services": list(record.provides),
            "remotes": [],
            "tools": [],
        },
        "invoke": {"operations": ops},
    }


class PluginRuntimeService(Service):
    """`ctx.pluginRuntime`：B 轨 installed 与 C 轨 dynamic 的统一运行时。"""

    def __init__(self, ctx: Context, *, allow_define: bool = False,
                 c_approval: str = "ask"):
        super().__init__(ctx, "pluginRuntime")
        if c_approval not in ("ask", "off"):
            raise ValueError('c_approval must be "ask" or "off"')
        self.allow_define = allow_define
        self.c_approval = c_approval
        self._dynamic = DynamicPluginRegistry(ctx)
        self._runs: dict[str, _RunRecord] = {}
        self._plugin_runs: dict[str, str] = {}
        self._dyn_plugin_ids: dict[str, str] = {}
        self._run_counter = 0
        self._dyn_plugin_counter = 0
        self._disposers = [
            ctx.on("plugin-manager/changed", self._on_plugin_manager_changed),
        ]
        if c_approval == "off" and allow_define:
            _LOG.warning(
                "pluginRuntime: C-track approval off while define is enabled (dev only)",
            )
        self._eager_activate_all()

    def inventory(self, session_id: str | None = None) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        manager = self.ctx.get("pluginManager")
        if manager is not None:
            for bundle in manager.list_bundles():
                if not bundle.get("enabled") or not bundle.get("installed"):
                    continue
                name = bundle["name"]
                directory = manager.installed_plugin_directory(name)
                if directory is None:
                    continue
                manifest = load_plugin_manifest(directory)
                policy = parse_runtime_policy(manifest)
                if not self._visible(policy["visibility"], session_id):
                    continue
                run_id = self._plugin_runs.get(name)
                status = "running" if run_id is not None else "defined"
                session_id = None
                if run_id is not None:
                    rec = self._runs.get(run_id)
                    if rec is not None:
                        session_id = rec.session_id
                rows.append({
                    "pluginId": name,
                    "packageId": manifest["version"],
                    "kind": "installed",
                    "status": status,
                    "ownerScope": policy["anchor"],
                    "visibility": policy["visibility"],
                    "residency": policy["residency"],
                    **({"sessionId": session_id} if session_id else {}),
                    **({"runId": run_id} if run_id is not None else {}),
                })
        for pkg_id in self._dynamic.list():
            if not self._visible("session", session_id):
                continue
            logical = self._dyn_plugin_ids.get(pkg_id, pkg_id)
            run_id = self._dynamic._pkg_runs.get(pkg_id)  # noqa: SLF001
            dyn_session = None
            if run_id and run_id in self._runs:
                dyn_session = self._runs[run_id].session_id
            rows.append({
                "pluginId": logical,
                "packageId": pkg_id,
                "kind": "dynamic",
                "status": "running" if run_id else "defined",
                "ownerScope": "session",
                "visibility": "session",
                "residency": "on-demand",
                **({"sessionId": dyn_session} if dyn_session else {}),
                **({"runId": run_id} if run_id else {}),
            })
        return {"rows": rows}

    def define(self, request: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_define:
            raise PluginRuntimeFault(
                "plugin-runtime/policy-denied",
                "pluginRuntime/define is disabled for this deployment",
                {},
            )
        session_id = request.get("sessionId")
        if not isinstance(session_id, str) or session_id == "":
            raise PluginRuntimeFault(
                "plugin-runtime/session-mismatch",
                "sessionId is required",
                {},
            )
        name = request.get("name")
        purpose = request.get("purpose")
        module = request.get("module")
        if not isinstance(name, str) or name.strip() == "":
            raise PluginRuntimeFault("gateway/bad-request", "name is required", {})
        if not isinstance(purpose, str) or purpose.strip() == "":
            raise PluginRuntimeFault("gateway/bad-request", "purpose is required", {})
        if not isinstance(module, str) or module.strip() == "":
            raise PluginRuntimeFault("gateway/bad-request", "module is required", {})
        provides = request.get("provides")
        provide_list = [item for item in provides if isinstance(item, str)] if isinstance(provides, list) else []
        self._require_c_track_approval(
            "define",
            session_id,
            {"name": name.strip(), "module": module.strip(), "provides": provide_list},
        )

        def apply(scope: Context) -> None:
            apply_fn = _import_apply("", module.strip())
            apply_fn(scope)

        pkg_id = self._dynamic.define(
            "new", module.strip(), provides=provide_list, apply=apply)
        self._dyn_plugin_counter += 1
        plugin_id = f"dyn-{self._dyn_plugin_counter}"
        self._dyn_plugin_ids[pkg_id] = plugin_id
        return {"pluginId": plugin_id, "packageId": pkg_id, "sessionId": session_id}

    def undefine(self, request: dict[str, Any]) -> dict[str, Any]:
        plugin_id = request.get("pluginId")
        if not isinstance(plugin_id, str) or plugin_id == "":
            raise PluginRuntimeFault("gateway/bad-request", "pluginId is required", {})
        pkg_id = self._resolve_package_id(plugin_id)
        if pkg_id is None:
            raise PluginRuntimeFault("plugin-runtime/not-found", f"unknown plugin {plugin_id}", {})
        active = self._plugin_runs.get(plugin_id)
        if active is not None:
            self.deactivate({"runId": active})
        result = self._dynamic.undefine(pkg_id)
        self._dyn_plugin_ids.pop(pkg_id, None)
        return result

    def activate(self, request: dict[str, Any]) -> dict[str, Any]:
        session_id = request.get("sessionId")
        if not isinstance(session_id, str) or session_id == "":
            raise PluginRuntimeFault(
                "plugin-runtime/session-mismatch",
                "sessionId is required",
                {},
            )
        plugin_id = request.get("pluginId")
        if not isinstance(plugin_id, str) or plugin_id == "":
            raise PluginRuntimeFault("gateway/bad-request", "pluginId is required", {})
        mode = request.get("mode", "run")
        if mode not in ("run", "replace"):
            raise PluginRuntimeFault("gateway/bad-request", "mode must be run|replace", {})

        manager = self.ctx.get("pluginManager")
        if manager is not None and manager.installed_plugin_directory(plugin_id) is not None:
            return self._activate_installed(manager, plugin_id, session_id, mode)

        pkg_id = self._resolve_package_id(plugin_id)
        if pkg_id is not None:
            self._require_c_track_approval(
                "activate",
                session_id,
                {"pluginId": plugin_id, "packageId": pkg_id, "kind": "dynamic"},
            )
            receipt = self._dynamic.run(pkg_id)
            run_id = receipt["runId"]
            provides = list(self._dynamic.query(pkg_id).get("provides") or [])
            logical = self._dyn_plugin_ids.get(pkg_id, plugin_id)
            record = self._register_run(
                run_id, logical, pkg_id, "dynamic", "session", session_id, provides,
            )
            return {"runId": record.run_id, "generation": record.generation,
                    "surface": _build_surface(record)}

        raise PluginRuntimeFault("plugin-runtime/not-found", f"unknown plugin {plugin_id}", {})

    def deactivate(self, request: dict[str, Any]) -> dict[str, Any]:
        run_id = request.get("runId")
        if not isinstance(run_id, str) or run_id == "":
            raise PluginRuntimeFault("gateway/bad-request", "runId is required", {})
        record = self._runs.pop(run_id, None)
        if record is None:
            raise PluginRuntimeFault("plugin-runtime/not-found", f"unknown run {run_id}", {})
        self._plugin_runs.pop(record.plugin_id, None)
        if record.kind == "dynamic":
            self._dynamic.stop(run_id)
        elif record.scope is not None and not record.borrowed:
            record.scope.dispose()
        return {"status": "stopped", "runId": run_id}

    def invoke(self, request: dict[str, Any]) -> dict[str, Any]:
        run_id = request.get("runId")
        plugin_id_arg = request.get("pluginId")
        has_run = isinstance(run_id, str) and run_id != ""
        has_lazy = (
            isinstance(plugin_id_arg, str) and plugin_id_arg != ""
            and isinstance(request.get("sessionId"), str)
            and request.get("sessionId") != ""
        )
        if has_lazy and not has_run:
            return self._invoke_lazy_installed(request)
        operation_id = request.get("operationId")
        generation = request.get("generation")
        if not has_run:
            raise PluginRuntimeFault(
                "gateway/bad-request",
                "runId is required unless pluginId and sessionId are provided for lazy residency",
                {},
            )
        if not isinstance(generation, int) or isinstance(generation, bool):
            raise PluginRuntimeFault("gateway/bad-request", "generation must be an integer", {})
        if not isinstance(operation_id, str) or operation_id == "":
            raise PluginRuntimeFault("gateway/bad-request", "operationId is required", {})
        record = self._runs.get(run_id)
        if record is None:
            raise PluginRuntimeFault("plugin-runtime/not-found", f"unknown run {run_id}", {})
        if record.generation != generation:
            raise PluginRuntimeFault(
                "plugin-runtime/stale-generation",
                "run generation does not match",
                {"expected": record.generation, "got": generation},
            )
        if record.status != "running":
            raise PluginRuntimeFault("plugin-runtime/not-active", "run is not active", {})
        if not operation_id.startswith("service:"):
            raise PluginRuntimeFault(
                "plugin-runtime/not-found",
                f"unknown operation {operation_id}",
                {},
            )
        service_key = operation_id[len("service:"):]
        if service_key not in record.provides:
            raise PluginRuntimeFault(
                "plugin-runtime/not-found",
                f"service {service_key!r} not provided by this run",
                {},
            )
        payload = request.get("input")
        if payload is not None and not isinstance(payload, dict):
            raise PluginRuntimeFault("gateway/bad-request", "input must be an object", {})
        payload = payload or {}
        if record.kind == "dynamic":
            value = self._dynamic.invoke(run_id, service_key, **payload)
        else:
            host = self.ctx if record.borrowed else record.scope
            fn = host.get(service_key) if host is not None else None
            if fn is None:
                raise PluginRuntimeFault(
                    "plugin-runtime/not-active",
                    f"service {service_key!r} is unavailable",
                    {},
                )
            value = fn(**payload) if payload else fn()
        return {"ok": True, "value": value}

    def _invoke_lazy_installed(self, request: dict[str, Any]) -> dict[str, Any]:
        plugin_id = request.get("pluginId")
        session_id = request.get("sessionId")
        operation_id = request.get("operationId")
        if not isinstance(plugin_id, str) or plugin_id == "":
            raise PluginRuntimeFault("gateway/bad-request", "pluginId is required", {})
        if not isinstance(session_id, str) or session_id == "":
            raise PluginRuntimeFault("gateway/bad-request", "sessionId is required", {})
        if not isinstance(operation_id, str) or operation_id == "":
            raise PluginRuntimeFault("gateway/bad-request", "operationId is required", {})
        residency = self._installed_residency(plugin_id)
        if residency is None:
            raise PluginRuntimeFault(
                "plugin-runtime/not-found",
                f"unknown installed plugin {plugin_id}",
                {},
            )
        if residency != "lazy":
            raise PluginRuntimeFault(
                "gateway/bad-request",
                "pluginId/sessionId invoke requires residency lazy; call activate first",
                {"residency": residency},
            )
        run_id = self._plugin_runs.get(plugin_id)
        if run_id is None:
            activated = self.activate({
                "sessionId": session_id,
                "pluginId": plugin_id,
                "mode": "run",
            })
            run_id = activated["runId"]
            generation = activated["generation"]
        else:
            record = self._runs[run_id]
            generation = request.get("generation")
            if generation is None:
                generation = record.generation
            elif not isinstance(generation, int) or isinstance(generation, bool):
                raise PluginRuntimeFault(
                    "gateway/bad-request",
                    "generation must be an integer",
                    {},
                )
        inner = {
            "runId": run_id,
            "generation": generation,
            "operationId": operation_id,
            "input": request.get("input"),
        }
        return self.invoke(inner)

    def _installed_residency(self, plugin_id: str) -> str | None:
        manager = self.ctx.get("pluginManager")
        if manager is None:
            return None
        directory = manager.installed_plugin_directory(plugin_id)
        if directory is None:
            return None
        manifest = load_plugin_manifest(directory)
        return parse_runtime_policy(manifest)["residency"]

    def status(self, request: dict[str, Any]) -> dict[str, Any]:
        run_id = request.get("runId")
        if isinstance(run_id, str) and run_id != "":
            record = self._runs.get(run_id)
            if record is None:
                raise PluginRuntimeFault("plugin-runtime/not-found", f"unknown run {run_id}", {})
            return {
                "runId": record.run_id,
                "generation": record.generation,
                "pluginId": record.plugin_id,
                "packageId": record.package_id,
                "kind": record.kind,
                "status": record.status,
                "sessionId": record.session_id,
                "surface": _build_surface(record),
            }
        plugin_id = request.get("pluginId")
        if isinstance(plugin_id, str) and plugin_id != "":
            run_id = self._plugin_runs.get(plugin_id)
            if run_id is None:
                return {"pluginId": plugin_id, "status": "defined"}
            return self.status({"runId": run_id})
        raise PluginRuntimeFault(
            "gateway/bad-request",
            "runId or pluginId is required",
            {},
        )

    def _activate_installed(self, manager: Any, plugin_id: str,
                            session_id: str, mode: str) -> dict[str, Any]:
        directory = manager.installed_plugin_directory(plugin_id)
        if directory is None:
            raise PluginRuntimeFault("plugin-runtime/not-found", f"unknown plugin {plugin_id}", {})
        manifest = load_plugin_manifest(directory)
        policy = parse_runtime_policy(manifest)
        if policy["anchor"] == "session":
            owner_session = session_id
        else:
            owner_session = None
        if policy["visibility"] == "session" and owner_session is None:
            raise PluginRuntimeFault(
                "plugin-runtime/session-mismatch",
                "session-scoped visibility requires session anchor or sessionId",
                {},
            )
        existing = self._plugin_runs.get(plugin_id)
        if existing is not None:
            if mode != "replace":
                record = self._runs[existing]
                return {"runId": record.run_id, "generation": record.generation,
                        "surface": _build_surface(record)}
            self.deactivate({"runId": existing})

        parent = self.ctx
        provides = list(manifest.get("provides") or [])
        discovered = list(provides) if provides else [plugin_id]
        if all(parent.get(key) is not None for key in discovered):
            self._run_counter += 1
            run_id = f"spr-run-{self._run_counter}"
            record = _RunRecord(
                run_id=run_id,
                generation=1,
                plugin_id=plugin_id,
                package_id=manifest["version"],
                kind="installed",
                anchor=policy["anchor"],
                session_id=owner_session,
                scope=None,
                status="running",
                borrowed=True,
                provides=discovered,
            )
            self._runs[run_id] = record
            self._plugin_runs[plugin_id] = run_id
            return {"runId": run_id, "generation": record.generation,
                    "surface": _build_surface(record)}

        apply_fn = _import_apply(directory, manifest["module"])
        scope_label = f"spr:{plugin_id}:{session_id}" if owner_session else f"spr:{plugin_id}"
        scope = parent.create_scope(scope_label)
        for key in discovered:
            if parent.get(key) is not None:
                scope.dispose()
                raise PluginRuntimeFault(
                    "plugin-runtime/conflict",
                    f"service {key!r} already exists on host",
                    {},
                )
        apply_fn(scope)
        resolved = list(discovered)
        if not resolved:
            candidate = scope.get(plugin_id)
            if candidate is not None:
                resolved.append(plugin_id)

        self._run_counter += 1
        run_id = f"spr-run-{self._run_counter}"
        record = _RunRecord(
            run_id=run_id,
            generation=1,
            plugin_id=plugin_id,
            package_id=manifest["version"],
            kind="installed",
            anchor=policy["anchor"],
            session_id=owner_session,
            scope=scope,
            status="running",
            provides=resolved,
        )
        self._runs[run_id] = record
        self._plugin_runs[plugin_id] = run_id
        return {"runId": run_id, "generation": record.generation,
                "surface": _build_surface(record)}

    def _register_run(self, run_id: str, plugin_id: str, package_id: str,
                      kind: str, anchor: str, session_id: str | None,
                      provides: list[str]) -> _RunRecord:
        record = _RunRecord(
            run_id=run_id,
            generation=1,
            plugin_id=plugin_id,
            package_id=package_id,
            kind=kind,
            anchor=anchor,
            session_id=session_id,
            scope=self._dynamic._runs[run_id],  # noqa: SLF001
            status="running",
            provides=provides,
        )
        self._runs[run_id] = record
        self._plugin_runs[plugin_id] = run_id
        return record

    def _resolve_package_id(self, plugin_id: str) -> str | None:
        if plugin_id in self._dynamic.list():
            return plugin_id
        for pkg_id, logical in self._dyn_plugin_ids.items():
            if logical == plugin_id:
                return pkg_id
        return None

    @staticmethod
    def _visible(visibility: str, session_id: str | None) -> bool:
        if visibility == "operator":
            return True
        return session_id is not None

    def _require_c_track_approval(self, operation: str, session_id: str,
                                  detail: dict[str, Any]) -> None:
        if self.c_approval == "off":
            _LOG.warning(
                "pluginRuntime: skipping C-track approval for %s (approval=off)",
                operation,
            )
            return
        request = {
            "toolName": f"pluginRuntime:{operation}",
            "reason": f"pluginRuntime {operation}",
            "sessionId": session_id,
            "pluginRuntime": detail,
        }
        try:
            answer = self.ctx.waterfall("approval/request", request)
        except Exception:
            answer = "unavailable"
        if answer != "allowed-once":
            raise PluginRuntimeFault(
                "plugin-runtime/policy-denied",
                f"approval required for pluginRuntime {operation}",
                {"outcome": answer},
            )

    def _on_plugin_manager_changed(self, _payload: dict[str, Any]) -> None:
        self._eager_activate_all()

    def _eager_activate_all(self) -> None:
        manager = self.ctx.get("pluginManager")
        if manager is None:
            return
        for bundle in manager.list_bundles():
            if not bundle.get("enabled") or not bundle.get("installed"):
                continue
            plugin_id = bundle["name"]
            if plugin_id in self._plugin_runs:
                continue
            directory = manager.installed_plugin_directory(plugin_id)
            if directory is None:
                continue
            manifest = load_plugin_manifest(directory)
            policy = parse_runtime_policy(manifest)
            if policy["residency"] != "eager" or policy["anchor"] != "process":
                continue
            try:
                self.activate({
                    "sessionId": PROCESS_OPERATOR_SESSION_ID,
                    "pluginId": plugin_id,
                    "mode": "run",
                })
            except PluginRuntimeFault as error:
                _LOG.info(
                    "pluginRuntime: eager activate skipped for %s: %s",
                    plugin_id,
                    error,
                )


def install_plugin_runtime(
    ctx: Context,
    *,
    allow_define: bool = False,
    c_approval: str = "ask",
) -> PluginRuntimeService:
    existing = ctx.get("pluginRuntime")
    if existing is not None:
        return existing
    service = PluginRuntimeService(
        ctx, allow_define=allow_define, c_approval=c_approval)
    from .cordis_inspect import install_cordis_inspect
    from .dynamic_cordis_runner_shim import install_dynamic_cordis_runner_shim
    from .tool_cordis import install_tool_cordis

    install_dynamic_cordis_runner_shim(ctx)
    install_cordis_inspect(ctx)
    install_tool_cordis(ctx)
    return service