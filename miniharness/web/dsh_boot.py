"""官方 DSH Web boot 桥：injection 行 + manifest 加载（对齐 `dsh-client-modules` bootInjections）。"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

from .index_inject import IndexInjection

CLIENT_MODULES_ID = "@deepseek-ai/dsh-client-modules"

# 与 `scripts/compose_dsh_boot.mjs` 过滤表同步；默认加载 Cordis client（S1 shim），
# `MINIHARNESS_OFFICIAL_DSH_SKIP_CORDIS_RUNNER=1` 时省略。
S2_EXCLUDED_OFFICIAL_WEB_CLIENT_PLUGINS = frozenset({
    "@deepseek-ai/dsh-cordis-client-runner",
    "@deepseek-ai/dsh-client-ui-cordis",
})

_MODULE_LOADER_QUEUE = f"""(()=>{{
const pendingQueue=[]
window.__ModuleLoader__={{
  mode:"queue",
  pendingQueue,
  load(registration){{pendingQueue.push(registration)}},
  create(options){{
    if(this.mode!=="queue")throw new Error("client-modules: window.__ModuleLoader__.create called after module-system boot")
    const index=pendingQueue.findIndex(registration=>registration.id==={json.dumps(CLIENT_MODULES_ID)})
    const registration=pendingQueue[index]
    if(registration===undefined)throw new Error("client-modules: HTML did not preload {CLIENT_MODULES_ID}/client.js")
    pendingQueue.splice(index,1)
    const exports=registration.factory(specifier=>{{
      throw new Error('client-modules: {CLIENT_MODULES_ID}/client.js requested external "'+specifier+'" before the module system existed')
    }})
    if(typeof exports!=="object"||exports===null||typeof exports.createClientModuleSystem!=="function"||typeof exports.apply!=="function"){{
      throw new Error("client-modules: {CLIENT_MODULES_ID}/client.js did not export the bootstrap module face")
    }}
    return exports.createClientModuleSystem(this,{{id:registration.id,exports}},options)
  }}
}}
}})()"""


def boot_injections(graph: dict[str, Any]) -> list[IndexInjection]:
    """与 `@deepseek-ai/dsh-client-modules` `bootInjections(graph)` 同序同行。"""
    batches = graph.get("batches") or []
    bootstrap = [batch for batch in batches if batch.get("phase") == "bootstrap"]
    application = [batch for batch in batches if batch.get("phase") == "application"]
    rows: list[IndexInjection] = [
        {"kind": "script", "placement": "head", "text": _MODULE_LOADER_QUEUE},
    ]
    for batch in application:
        rows.append({"kind": "script-preload", "src": batch["url"]})
    for batch in bootstrap:
        rows.append({"kind": "script-src", "placement": "head", "src": batch["url"]})
    rows.append({"kind": "global", "name": "__DSH_BOOT__", "value": graph})
    # mini 宿主无原生 OS 目录选择器，只实现 directoryPicker/list|createDirectory（browse）。
    # 须显式广告 browse，否则官方面无法挂载「添加工作区」目录流。
    rows.append({
        "kind": "global",
        "name": "__DSH_DIRECTORY_PICKER_BACKEND__",
        "value": {"kind": "browse"},
    })
    return rows


@dataclass(frozen=True)
class OfficialDshBoot:
    graph: dict[str, Any]
    routes: dict[str, dict[str, Any]]


_CACHED_BOOT: OfficialDshBoot | None | bool = False


def _default_manifest_path() -> str | None:
    explicit = os.environ.get("MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST")
    if explicit:
        return explicit
    root = os.environ.get("MINIHARNESS_DSH_ROOT")
    if root:
        return os.path.join(root, ".mini-official-boot", "boot-manifest.json")
    workspace = os.environ.get("MINIHARNESS_WORKSPACE_ROOT")
    if workspace:
        return os.path.join(
            workspace,
            "mini-deepseek-harness-python",
            ".official-dsh",
            "boot-manifest.json",
        )
    repo_guess = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", ".official-dsh", "boot-manifest.json")
    )
    return repo_guess


def official_boot_enabled() -> bool:
    raw = os.environ.get("MINIHARNESS_OFFICIAL_DSH_BOOT", "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    path = _default_manifest_path()
    return path is not None and os.path.isfile(path)


def load_official_boot() -> OfficialDshBoot | None:
    """加载 boot-manifest；未启用或文件缺失时返回 None。"""
    global _CACHED_BOOT
    if _CACHED_BOOT is False:
        if not official_boot_enabled():
            _CACHED_BOOT = None
        else:
            path = _default_manifest_path()
            if path is None or not os.path.isfile(path):
                _CACHED_BOOT = None
            else:
                with open(path, "r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                graph = payload["graph"]
                routes = payload["routes"]
                _CACHED_BOOT = OfficialDshBoot(graph=graph, routes=routes)
    if _CACHED_BOOT is None:
        return None
    return _CACHED_BOOT


def transform_index_html(body: bytes) -> bytes:
    boot = load_official_boot()
    if boot is None:
        return body
    html = body.decode("utf-8")
    injected = boot_injections(boot.graph)
    from .index_inject import render_index_injections

    return render_index_injections(html, injected).encode("utf-8")