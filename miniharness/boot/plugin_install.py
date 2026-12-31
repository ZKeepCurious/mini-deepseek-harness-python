"""Python 载体上的插件预检（对齐 plugin-manager inspect 的 path/python 面）。

上游 inspect 读 registry/path/git/tarball；mini 无 pnpm，只接受：
  * `path:<absolute-dir>`：目录内 `plugin.yaml`（id/module/version）
  * `python:<import.path>`：当前解释器可导入的 Cordis `apply` 模块
其余形态返回 `refused`，不假装 npm 安装。
"""
from __future__ import annotations

import importlib.util
import os
from typing import Any

import yaml

__all__ = [
    "inspect_spec",
    "load_plugin_manifest",
    "parse_install_spec",
]


def parse_install_spec(spec: str) -> dict:
    """把安装规格拆成 kind + 定位信息（对齐 InstallSpecKind）。"""
    if not isinstance(spec, str) or not spec.strip():
        return {"kind": None, "problem": "invalid-spec", "reason": "spec must be a nonempty string"}
    trimmed = spec.strip()
    if trimmed.startswith("path:"):
        path = trimmed[5:]
        if not os.path.isabs(path):
            return {"kind": "path", "problem": "invalid-spec",
                    "reason": f"path spec must be absolute: {path}"}
        return {"kind": "path", "path": os.path.normpath(path)}
    if trimmed.startswith("python:") or trimmed.startswith("python-module:"):
        prefix = "python-module:" if trimmed.startswith("python-module:") else "python:"
        module = trimmed[len(prefix):].strip()
        if not module:
            return {"kind": "registry", "problem": "invalid-spec",
                    "reason": "python spec must name a module"}
        return {"kind": "registry", "module": module}
    if os.path.isabs(trimmed) and os.path.isdir(trimmed):
        return {"kind": "path", "path": os.path.normpath(trimmed)}
    return {
        "kind": None,
        "problem": "not-a-bundle",
        "reason": (
            "mini installs Python modules via path:<dir> or python:<module>; "
            f"npm/git/tarball specs are not a Python bundle: {trimmed}"
        ),
    }


def load_plugin_manifest(directory: str) -> dict:
    """读 path 规格目录的 plugin.yaml。缺文件或字段不全视为 not-a-bundle。"""
    manifest_path = os.path.join(directory, "plugin.yaml")
    if not os.path.isfile(manifest_path):
        raise ValueError(f"{directory} has no plugin.yaml")
    with open(manifest_path, encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    if not isinstance(raw, dict):
        raise ValueError("plugin.yaml must be a mapping")
    plugin_id = raw.get("id")
    module = raw.get("module")
    version = raw.get("version")
    if not isinstance(plugin_id, str) or not plugin_id.strip():
        raise ValueError("plugin.yaml id must be a nonempty string")
    if not isinstance(module, str) or not module.strip():
        raise ValueError("plugin.yaml module must be a nonempty string")
    if not isinstance(version, str) or not version.strip():
        raise ValueError("plugin.yaml version must be a nonempty string")
    manifest = {
        "id": plugin_id.strip(),
        "module": module.strip(),
        "version": version.strip(),
    }
    description = raw.get("description")
    if isinstance(description, str) and description.strip():
        manifest["description"] = description.strip()
    runtime = raw.get("runtime")
    if isinstance(runtime, dict):
        manifest["runtime"] = dict(runtime)
    provides = raw.get("provides")
    if isinstance(provides, list):
        manifest["provides"] = [item for item in provides if isinstance(item, str) and item]
    return manifest


def parse_runtime_policy(manifest: dict) -> dict[str, str]:
    """SPR 三轴默认值（design-server-plugin-runtime §6.2）。"""
    runtime = manifest.get("runtime")
    if not isinstance(runtime, dict):
        runtime = {}
    anchor = runtime.get("anchor", "process")
    visibility = runtime.get("visibility", "operator")
    residency = runtime.get("residency", "lazy")
    if anchor not in ("process", "session"):
        raise ValueError(f"runtime.anchor must be process|session, got {anchor!r}")
    if visibility not in ("operator", "session"):
        raise ValueError(f"runtime.visibility must be operator|session, got {visibility!r}")
    if residency not in ("eager", "lazy", "on-demand"):
        raise ValueError(
            f"runtime.residency must be eager|lazy|on-demand, got {residency!r}")
    return {"anchor": anchor, "visibility": visibility, "residency": residency}


def inspect_spec(spec: str, *, installed_ids: set[str] | None = None) -> dict:
    """预检一次规格：accepted 或 refused（不写盘、不跑脚本）。"""
    parsed = parse_install_spec(spec)
    if parsed.get("problem"):
        return {
            "status": "refused",
            "problem": parsed["problem"],
            "reason": parsed["reason"],
        }
    known = installed_ids or set()
    if parsed["kind"] == "path":
        path = parsed["path"]
        if not os.path.isdir(path):
            return {
                "status": "refused",
                "problem": "not-found",
                "reason": f"directory does not exist: {path}",
            }
        try:
            manifest = load_plugin_manifest(path)
        except ValueError as error:
            return {
                "status": "refused",
                "problem": "not-a-bundle",
                "reason": str(error),
            }
        if manifest["id"] in known:
            return {
                "status": "refused",
                "problem": "already-installed",
                "reason": f'bundle "{manifest["id"]}" is already in the profile',
            }
        accepted: dict[str, Any] = {
            "status": "accepted",
            "kind": "path",
            "name": manifest["id"],
            "version": manifest["version"],
            "bundle": True,
            "registry": None,
            "module": manifest["module"],
            "path": path,
        }
        if "description" in manifest:
            accepted["description"] = manifest["description"]
        return accepted
    module = parsed["module"]
    found = importlib.util.find_spec(module)
    if found is None:
        return {
            "status": "refused",
            "problem": "not-found",
            "reason": f"python module is not importable: {module}",
        }
    name = module.rsplit(".", 1)[-1]
    if name in known or module in known:
        return {
            "status": "refused",
            "problem": "already-installed",
            "reason": f'bundle "{name}" is already in the profile',
        }
    return {
        "status": "accepted",
        "kind": "registry",
        "name": name,
        "bundle": True,
        "registry": None,
        "module": module,
    }
