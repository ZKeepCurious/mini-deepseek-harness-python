"""当前 profile 的插件管理（对齐 packages/boot/plugin-manager/src/index.ts）。

覆盖：
  * `listPlugins()` → `PluginInfo[]`（inventory 四字段 + `patchId` 或
    `readOnlyReason`，对齐上游 index.ts:291-313）；
  * `setPluginEnabled(id, enabled)` → `ChangeResult`：把 `disabled` 意图写入
    profile 的 `cordis.patch.yml`，经 `reconcileProfilePatches` 正常路径应用，
    失败回滚文件（对齐上游 patch.ts `writePluginEnabled` + index.ts:491-502）；
  * `inspect` / `installBundle` / `cancelInstall` / `waitForInstall` /
    `listBundles`：Python `path:` / `python:` 规格；npm/git/tarball 预检拒绝。

载体差异（登记）：
  * 上游安装走 pnpm；mini 把 path 目录复制进 profile `installed-plugins/`，
    或启用已可导入的 Python 模块，不执行构建脚本。新插件以 `insert`
    补丁写入（无 id 时追加到根条目表）；仅 `{id, disabled}` 不能创建新行。
  * 上游 `profileContext` 在 mini 由 `ConfigEditor` 的 profile 目录与 patch
    路径承担。
  * 上游 `hmr` 缺失时返回 `restart-required`；mini 的 Loader 对账总是同步
    应用，故成功即 `applied`。
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any

from .plugin_install import inspect_spec, load_plugin_manifest
from .profile_compatibility import (
    read_profile_compatibility,
    set_profile_version_exemption,
)

from filelock import FileLock, Timeout

from packaging.version import InvalidVersion, Version

from ..core.scope import Context, FiberState, Service
from .boot import reconcile_profile_patches
from .config_editor import (
    DOCUMENT_LOCK_WAIT_SECONDS,
    ConfigEditor,
    _flatten,
    _round_trip_dump,
    _write_atomic,
)
from .profile import compose_entries, read_profile_patches

__all__ = [
    "ManagementFailure",
    "PluginManager",
    "PluginManagerRemoteError",
    "install_plugin_manager",
]

_LANGUAGE_TAG = re.compile(r"^[a-zA-Z]{2,3}(-[a-zA-Z0-9]+)*$")


class ManagementFailure(Exception):
    """可预期的管理拒绝（对齐上游 ManagementFailure：code 进 ChangeResult.error）。"""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class PluginManagerRemoteError(Exception):
    """readBundleDetail 等须映射为 `plugin-manager/*` Remote 错误。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _row_module(row: dict) -> Any:
    return row.get("name") or row.get("module")


class PluginManager(Service):
    """`ctx.pluginManager`：当前 profile 的插件启用管理服务。"""

    provide = "pluginManager"

    def __init__(self, ctx: Context, editor: ConfigEditor):
        super().__init__(ctx, "pluginManager")
        self._editor = editor
        self._installs: dict[str, dict] = {}
        self._restore_installed_paths()

    # ---------- Remote 方法 ----------

    def list_plugins(self) -> list[dict]:
        """当前 Loader 条目 + 可持久化的 patch 目标（对齐上游 listPlugins）。"""
        loader = self.ctx.get("loader")
        if loader is None:
            return []
        rows = self._composed_rows()
        plugins: list[dict] = []
        for entry in loader.entries():
            if entry.options.get("group"):
                continue
            module_name = _row_module(entry.options)
            item = {
                "entryId": entry.id,
                "moduleName": module_name,
                "enabled": not entry.disabled,
                "fiberPhase": (None if entry.fiber is None
                               or entry.fiber.state == FiberState.DISPOSED
                               else entry.fiber.state),
            }
            candidates = [row for row in rows if row.get("id") == entry.options.get("id")]
            candidate = candidates[0] if len(candidates) == 1 else None
            if (candidate is None
                    or _row_module(candidate) != module_name
                    or not self._root_include_owned(entry)):
                item["readOnlyReason"] = "unaddressable"
            else:
                item["patchId"] = candidate.get("id")
            plugins.append(item)
        return plugins

    def set_plugin_enabled(self, entry_id: str, enabled: bool) -> dict:
        """写入并应用一个条目的启用意图（对齐上游 setPluginEnabled）。"""
        result: dict = {
            "changed": False,
            "application": "applied",
            "stage": "enable",
            "target": entry_id,
            "enabled": enabled,
        }
        try:
            row = next((item for item in self.list_plugins()
                        if item["entryId"] == entry_id), None)
            if row is None:
                raise ManagementFailure("unknown-plugin")
            if "readOnlyReason" in row:
                raise ManagementFailure(row["readOnlyReason"])
            result["changed"] = self._write_enabled(
                row["patchId"], row["moduleName"], enabled)
            current = next((item for item in self.list_plugins()
                            if item["entryId"] == entry_id), None)
            if current is None or current["enabled"] != enabled:
                result["application"] = "overridden"
        except ManagementFailure as error:
            result["application"] = "failed"
            result["error"] = {"code": error.code}
        except Exception as error:  # noqa: BLE001 - 意外失败折算 operation-error
            result["application"] = "failed"
            result["error"] = {"code": "operation-error", "diagnostic": str(error)}
        finally:
            self.ctx.emit("plugin-manager/changed", {"reason": "plugin"})
        return result

    def list_bundles(self, names: list[str] | None = None) -> list[dict]:
        """按模块/补丁行投影 BundleInfo 子集（无 npm 清单时 official 恒 false）。"""
        wanted = set(names) if names else None
        bundles: list[dict] = []
        seen: set[str] = set()
        for row in self.list_plugins():
            name = row.get("patchId") or row.get("moduleName")
            if not isinstance(name, str) or name in seen:
                continue
            if wanted is not None and name not in wanted:
                continue
            seen.add(name)
            installed = "patchId" in row
            manifest = self._installed_manifest(name) if installed else None
            bundle = {
                "name": name,
                "official": False,
                "availability": "profile" if installed else "missing",
                "enabled": bool(row.get("enabled")),
                "installed": installed,
                "optional": False,
                "removable": installed,
                "rows": [{
                    "rowId": row.get("patchId") or row["entryId"],
                    "moduleName": row.get("moduleName"),
                    "entryId": row["entryId"],
                }],
                "overrides": [],
            }
            if manifest is not None:
                bundle["version"] = manifest["version"]
                description = manifest.get("description")
                if description:
                    bundle["description"] = description
            bundles.append(bundle)
        return bundles

    def inspect(self, spec: str, options: dict | None = None) -> dict:
        """预检规格；`options.registry` 在 Python 载体上忽略。"""
        return inspect_spec(spec, installed_ids=self._installed_ids())

    def install_bundle(self, spec: str, options: dict | None = None) -> dict:
        """安装 path/python 规格并写入 profile 补丁。"""
        options = dict(options or {})
        request_id = options.get("requestId") or str(uuid.uuid4())
        result: dict = {
            "changed": False,
            "application": "applied",
            "stage": "install",
            "target": spec,
            "enabled": options.get("enabled", True),
        }
        self._installs[request_id] = {"phase": "installing", "result": None}
        self.ctx.emit("plugin-manager/install-state", {
            "requestId": request_id, "phase": "installing",
        })
        try:
            self._installs[request_id]["phase"] = "applying"
            self.ctx.emit("plugin-manager/install-state", {
                "requestId": request_id, "phase": "applying",
            })
            inspection = inspect_spec(spec, installed_ids=self._installed_ids())
            if inspection.get("status") != "accepted":
                raise ManagementFailure(inspection.get("problem") or "invalid-spec")
            expected = options.get("expected")
            if isinstance(expected, dict):
                if expected.get("name") not in (None, inspection.get("name")):
                    raise ManagementFailure("unexpected-package")
                if (expected.get("version") is not None
                        and expected.get("version") != inspection.get("version")):
                    raise ManagementFailure("unexpected-package")
            module = inspection["module"]
            plugin_id = inspection["name"]
            if inspection["kind"] == "path":
                module = self._materialize_path(plugin_id, inspection["path"], module)
            enabled = options.get("enabled", True)
            result["changed"] = self._write_installed_row(plugin_id, module, enabled)
            result["bundle"] = plugin_id
            if inspection.get("version"):
                result["version"] = inspection["version"]
            result["target"] = plugin_id
            live = next(
                (item for item in self.list_plugins()
                 if item.get("patchId") == plugin_id
                 or item.get("moduleName") == module),
                None,
            )
            if live is None or live.get("enabled") != enabled:
                result["application"] = "overridden"
        except ManagementFailure as error:
            result["application"] = "failed"
            result["error"] = {"code": error.code}
        except Exception as error:  # noqa: BLE001 - 意外失败折算 operation-error
            result["application"] = "failed"
            result["error"] = {"code": "operation-error", "diagnostic": str(error)}
        finally:
            self._installs[request_id] = {"phase": None, "result": result}
            self.ctx.emit("plugin-manager/changed", {"reason": "install"})
        return result

    def cancel_install(self, request_id: str) -> dict:
        running = self._installs.get(request_id)
        if running is None or running.get("result") is not None:
            return {"status": "not-running"}
        if running.get("phase") == "applying":
            return {"status": "too-late"}
        running["phase"] = "cancelling"
        self.ctx.emit("plugin-manager/install-state", {
            "requestId": request_id, "phase": "cancelling",
        })
        return {"status": "cancelled"}

    def wait_for_install(self, request_id: str) -> dict:
        running = self._installs.get(request_id)
        if running is None:
            return {
                "changed": False,
                "application": "failed",
                "stage": "install",
                "target": request_id,
                "error": {"code": "not-running"},
            }
        if running.get("result") is not None:
            return running["result"]
        return {
            "changed": False,
            "application": "failed",
            "stage": "install",
            "target": request_id,
            "error": {"code": "not-running"},
        }

    def list_version_exemptions(self) -> dict:
        read = read_profile_compatibility(self._editor._profile_dir)
        return {"exemptions": read.exemptions, "warnings": read.warnings}

    def set_version_exemption(self, package_version: str, runtime_version: str,
                              enabled: bool, accept_risk: bool = False) -> dict:
        result: dict = {
            "changed": False,
            "application": "applied",
            "stage": "enable",
            "target": package_version,
            "enabled": enabled,
        }
        try:
            result["changed"] = set_profile_version_exemption(
                self._editor._profile_dir, package_version, runtime_version,
                enabled, accept_risk)
        except ValueError as error:
            result["application"] = "failed"
            result["error"] = {"code": "operation-error", "diagnostic": str(error)}
        except Exception as error:  # noqa: BLE001
            result["application"] = "failed"
            result["error"] = {"code": "operation-error", "diagnostic": str(error)}
        finally:
            self.ctx.emit("plugin-manager/changed", {"reason": "bundle"})
        return result

    def registries(self) -> dict:
        return {
            "registry": None,
            "fallbackRegistries": [],
            "resolved": None,
        }

    def list_versions(self, name: str, options: dict | None = None) -> dict:
        bundles = self.list_bundles([name])
        if not bundles:
            return {
                "status": "refused",
                "problem": "not-updatable",
                "reason": f"No such bundle: {name}",
                "attempts": [],
            }
        bundle = bundles[0]
        if not bundle.get("installed"):
            return {
                "status": "refused",
                "problem": "not-updatable",
                "reason": f"{name} is not an installed profile dependency",
                "attempts": [],
            }
        if bundle.get("official"):
            return {
                "status": "refused",
                "problem": "not-updatable",
                "reason": (
                    f"{name} is an official bundle and is not updated through "
                    "the registry"),
                "attempts": [],
            }
        manifest = self._installed_manifest(name)
        if manifest is None:
            return {
                "status": "refused",
                "problem": "not-updatable",
                "reason": (
                    f"{name} is not installed from a registry package; "
                    "listVersions applies to registry bundles only"),
                "attempts": [],
            }
        return {
            "status": "listed",
            "installed": manifest["version"],
            "registry": None,
            "attempts": [],
            "versions": [],
            "omitted": 0,
        }

    def update_bundle(self, name: str, version: str,
                      options: dict | None = None) -> dict:
        bundles = self.list_bundles([name])
        installed = ""
        if bundles:
            installed = str(bundles[0].get("version") or "")
        listing = self.list_versions(name)
        if listing["status"] == "refused":
            return self._update_failed(
                installed, version, name, listing["reason"])
        try:
            if (Version(version) <= Version(listing["installed"])):
                diagnostic = (
                    f"{version} is not a version newer than the installed "
                    f"{listing['installed']}")
                return self._update_failed(installed, version, name, diagnostic)
        except InvalidVersion:
            return self._update_failed(
                installed, version, name,
                f"{version} is not a version newer than the installed "
                f"{listing['installed']}")
        return self._update_failed(
            installed or listing["installed"], version, name,
            "mini updates registry bundles through path/python installs only; "
            "reinstall with installBundle instead")

    def read_bundle_detail(self, name: str, language: str,
                           options: dict | None = None) -> dict:
        if not isinstance(language, str) or not _LANGUAGE_TAG.fullmatch(language):
            raise PluginManagerRemoteError(
                "plugin-manager/invalid-language",
                f"Invalid language tag: {language!r}",
                {"language": language},
            )
        bundles = self.list_bundles([name])
        if not bundles:
            raise PluginManagerRemoteError(
                "plugin-manager/unknown-bundle",
                f"No such bundle: {name}",
                {"name": name},
            )
        directory = os.path.join(self._installed_root(), name)
        if os.path.isdir(directory):
            for filename in ("README.md", "readme.md", "README.rst"):
                markdown_path = os.path.join(directory, filename)
                if os.path.isfile(markdown_path):
                    markdown = Path(markdown_path).read_text(encoding="utf-8")
                    markdown = self._strip_markdown_front_matter(markdown)
                    return {
                        "status": "found",
                        "origin": "readme",
                        "path": filename,
                        "markdown": markdown,
                    }
        return {"status": "none"}

    def set_bundle_enabled(self, name: str, enabled: bool) -> dict:
        bundles = self.list_bundles([name])
        if not bundles:
            return self._bundle_change_failed(
                name, enabled, "unknown-plugin", stage="enable")
        bundle = bundles[0]
        if not bundle.get("installed"):
            return self._bundle_change_failed(
                name, enabled, "not-removable", stage="enable")
        combined: dict = {
            "changed": False,
            "application": "applied",
            "stage": "enable",
            "target": name,
            "enabled": enabled,
        }
        for row in bundle["rows"]:
            entry_id = row.get("entryId")
            if not isinstance(entry_id, str):
                continue
            partial = self.set_plugin_enabled(entry_id, enabled)
            combined["changed"] = combined["changed"] or partial.get("changed", False)
            if partial.get("application") == "failed":
                combined["application"] = "failed"
                combined["error"] = partial.get("error")
                return combined
            if partial.get("application") == "overridden":
                combined["application"] = "overridden"
        self.ctx.emit("plugin-manager/changed", {"reason": "bundle"})
        return combined

    def remove_bundle(self, name: str) -> dict:
        result: dict = {
            "changed": False,
            "application": "applied",
            "stage": "remove",
            "target": name,
        }
        try:
            bundles = self.list_bundles([name])
            if not bundles:
                raise ManagementFailure("not-removable")
            bundle = bundles[0]
            if not bundle.get("removable"):
                raise ManagementFailure("not-removable")
            if bundle.get("enabled"):
                disabled = self.set_bundle_enabled(name, False)
                if disabled.get("application") == "failed":
                    result.update(disabled)
                    result["stage"] = "remove"
                    return result
            for row in bundle["rows"]:
                phase = row.get("entryId")
                if not isinstance(phase, str):
                    continue
                live = next(
                    (item for item in self.list_plugins()
                     if item["entryId"] == phase), None)
                if live is not None and live.get("fiberPhase") not in (
                        None, "disposed"):
                    raise ManagementFailure("bundle-in-use")
            result["changed"] = self._remove_bundle_files(name)
            if bundle.get("installed"):
                target_dir = os.path.join(self._installed_root(), name)
                if os.path.isdir(target_dir):
                    shutil.rmtree(target_dir, ignore_errors=False)
        except ManagementFailure as error:
            result["application"] = "failed"
            result["error"] = {"code": error.code}
        except Exception as error:  # noqa: BLE001
            result["application"] = "failed"
            result["error"] = {"code": "operation-error", "diagnostic": str(error)}
        finally:
            self.ctx.emit("plugin-manager/changed", {"reason": "remove"})
        return result

    # ---------- 内部 ----------

    @staticmethod
    def _strip_markdown_front_matter(markdown: str) -> str:
        if not markdown.startswith("---\n"):
            return markdown
        end = markdown.find("\n---\n", 4)
        if end < 0:
            return markdown
        return markdown[end + 5 :]

    @staticmethod
    def _update_failed(installed: str, version: str, name: str,
                       diagnostic: str) -> dict:
        return {
            "from": installed,
            "to": version,
            "step": "check",
            "result": {
                "changed": False,
                "application": "failed",
                "stage": "install",
                "target": name,
                "error": {"code": "invalid-spec", "diagnostic": diagnostic},
            },
        }

    @staticmethod
    def _bundle_change_failed(name: str, enabled: bool, code: str,
                              stage: str = "enable") -> dict:
        return {
            "changed": False,
            "application": "failed",
            "stage": stage,
            "target": name,
            "enabled": enabled,
            "error": {"code": code},
        }

    def _installed_manifest(self, name: str) -> dict | None:
        directory = self.installed_plugin_directory(name)
        if directory is None:
            return None
        return load_plugin_manifest(directory)

    def installed_plugin_directory(self, plugin_id: str) -> str | None:
        """`installed-plugins/<plugin_id>` 目录；不存在则 None。"""
        directory = os.path.join(self._installed_root(), plugin_id)
        return directory if os.path.isdir(directory) else None

    def _remove_bundle_files(self, plugin_id: str) -> bool:
        lock_path = os.path.join(self._editor._profile_dir, "package.json")
        try:
            with FileLock(lock_path + ".lock", timeout=DOCUMENT_LOCK_WAIT_SECONDS):
                return self._remove_bundle_files_locked(plugin_id)
        except Timeout:
            raise RuntimeError(
                f"plugin-manager: timed out acquiring profile lock: {lock_path}") from None

    def _remove_bundle_files_locked(self, plugin_id: str) -> bool:
        path = self._editor.document_path
        try:
            before = Path(path).read_text(encoding="utf-8")
        except FileNotFoundError:
            return False
        from ruamel.yaml import YAML
        yaml_rt = YAML()
        yaml_rt.preserve_quotes = True
        document = yaml_rt.load(before) if before.strip() else []
        if document is None:
            document = []
        if not isinstance(document, list):
            raise RuntimeError("Profile patch must be a YAML sequence")
        document = self._purge_patch_rows(document, plugin_id)
        buffer = _round_trip_dump(document)
        if buffer == before:
            return False
        loaded = self._loaded_profile()
        from .profile import Profile
        edited = Profile(name=loaded.name, dir=loaded.dir, layers=loaded.layers,
                         patch_path=loaded.patch_path, patches=document,
                         skipped_bundles=loaded.skipped_bundles)
        effective_patches = read_profile_patches(
            "miniharness", edited, home=self._editor._home, overlays=None)
        _write_atomic(path, buffer)
        try:
            reconcile_profile_patches(
                self.ctx, effective_patches, bin_name="miniharness")
        except Exception:
            _write_atomic(path, before)
            reconcile_profile_patches(
                self.ctx,
                read_profile_patches("miniharness", loaded, home=self._editor._home,
                                     overlays=None),
                bin_name="miniharness")
            raise
        return True

    @staticmethod
    def _purge_patch_rows(document: list, plugin_id: str) -> list:
        purged: list = []
        for row in document:
            if not isinstance(row, dict):
                purged.append(row)
                continue
            if row.get("id") == plugin_id and "insert" not in row:
                continue
            if "insert" in row:
                inserts = row.get("insert")
                if isinstance(inserts, list):
                    kept = [item for item in inserts
                            if not (isinstance(item, dict)
                                    and item.get("id") == plugin_id)]
                    if kept:
                        purged.append({"insert": kept})
                continue
            purged.append(row)
        return purged

    def _loaded_profile(self):
        return self._editor._loaded_profile()

    def _composed_rows(self) -> list[dict]:
        loaded = self._loaded_profile()
        patches = read_profile_patches(
            "miniharness", loaded, home=self._editor._home, overlays=None)
        base_rows = self._editor._include_base_rows(
            self._editor._root_include_entry())
        return _flatten(compose_entries([patches], base_rows))

    @staticmethod
    def _root_include_owned(entry: Any) -> bool:
        parent = getattr(entry, "parent", None)
        tree = getattr(parent, "tree", None) if parent is not None else None
        owner = getattr(tree, "ctx", None) if tree is not None else None
        fiber = getattr(owner, "fiber", None) if owner is not None else None
        include_entry = getattr(fiber, "entry", None) if fiber is not None else None
        return getattr(include_entry, "id", None) == "include"

    def _write_enabled(self, patch_id: str, module_name: str, enabled: bool) -> bool:
        lock_path = os.path.join(self._editor._profile_dir, "package.json")
        try:
            with FileLock(lock_path + ".lock", timeout=DOCUMENT_LOCK_WAIT_SECONDS):
                return self._write_enabled_locked(patch_id, module_name, enabled)
        except Timeout:
            raise RuntimeError(
                f"plugin-manager: timed out acquiring profile lock: {lock_path}") from None

    def _write_enabled_locked(self, patch_id: str, module_name: str,
                              enabled: bool) -> bool:
        path = self._editor.document_path
        try:
            before = Path(path).read_text(encoding="utf-8")
        except FileNotFoundError:
            before = "[]\n"
        from ruamel.yaml import YAML
        yaml_rt = YAML()
        yaml_rt.preserve_quotes = True
        document = yaml_rt.load(before) if before.strip() else []
        if document is None:
            document = []
        if not isinstance(document, list):
            raise RuntimeError("Profile patch must be a YAML sequence")
        index = self._find_patch_row(document, patch_id, module_name)
        if index < 0:
            document.append({"id": patch_id, "disabled": not enabled})
        else:
            document[index]["disabled"] = not enabled
        buffer = _round_trip_dump(document)

        loaded = self._loaded_profile()
        from .profile import Profile
        edited = Profile(name=loaded.name, dir=loaded.dir, layers=loaded.layers,
                         patch_path=loaded.patch_path, patches=document,
                         skipped_bundles=loaded.skipped_bundles)
        effective_patches = read_profile_patches(
            "miniharness", edited, home=self._editor._home, overlays=None)
        base_rows = self._editor._include_base_rows(
            self._editor._root_include_entry())
        row = next((candidate for candidate in _flatten(
            compose_entries([effective_patches], base_rows))
            if candidate.get("id") == patch_id), None)
        if (row.get("disabled") or False) != (not enabled):
            raise RuntimeError(
                f'Enablement for "{patch_id}" is overridden by a home patch '
                "or command-line overlay")
        if buffer == before:
            return False
        _write_atomic(path, buffer)
        try:
            reconcile_profile_patches(
                self.ctx, effective_patches, bin_name="miniharness",
                required_ids=[patch_id] if enabled else None)
        except Exception:
            _write_atomic(path, before)
            reconcile_profile_patches(
                self.ctx,
                read_profile_patches("miniharness", loaded, home=self._editor._home,
                                     overlays=None),
                bin_name="miniharness")
            raise
        return True

    def _installed_ids(self) -> set[str]:
        ids: set[str] = set()
        for row in self.list_plugins():
            patch_id = row.get("patchId")
            module_name = row.get("moduleName")
            if isinstance(patch_id, str):
                ids.add(patch_id)
            if isinstance(module_name, str):
                ids.add(module_name)
        return ids

    def _installed_root(self) -> str:
        return os.path.join(self._editor._profile_dir, "installed-plugins")

    def _restore_installed_paths(self) -> None:
        root = self._installed_root()
        if not os.path.isdir(root):
            return
        for name in os.listdir(root):
            directory = os.path.join(root, name)
            if os.path.isdir(directory) and directory not in sys.path:
                sys.path.insert(0, directory)

    def _materialize_path(self, plugin_id: str, source: str, module: str) -> str:
        target = os.path.join(self._installed_root(), plugin_id)
        os.makedirs(self._installed_root(), exist_ok=True)
        if os.path.exists(target):
            shutil.rmtree(target)
        shutil.copytree(source, target)
        if target not in sys.path:
            sys.path.insert(0, target)
        return module

    def _write_installed_row(self, patch_id: str, module_name: str, enabled: bool) -> bool:
        lock_path = os.path.join(self._editor._profile_dir, "package.json")
        try:
            with FileLock(lock_path + ".lock", timeout=DOCUMENT_LOCK_WAIT_SECONDS):
                return self._write_installed_row_locked(patch_id, module_name, enabled)
        except Timeout:
            raise RuntimeError(
                f"plugin-manager: timed out acquiring profile lock: {lock_path}") from None

    def _write_installed_row_locked(self, patch_id: str, module_name: str,
                                    enabled: bool) -> bool:
        path = self._editor.document_path
        try:
            before = Path(path).read_text(encoding="utf-8")
        except FileNotFoundError:
            before = "[]\n"
        from ruamel.yaml import YAML
        yaml_rt = YAML()
        yaml_rt.preserve_quotes = True
        document = yaml_rt.load(before) if before.strip() else []
        if document is None:
            document = []
        if not isinstance(document, list):
            raise RuntimeError("Profile patch must be a YAML sequence")
        index = self._find_patch_row(document, patch_id, module_name)
        plugin_row = {
            "id": patch_id, "module": module_name, "disabled": not enabled,
        }
        if index < 0:
            document.append({"insert": [plugin_row]})
        else:
            document[index]["module"] = module_name
            document[index]["disabled"] = not enabled
        buffer = _round_trip_dump(document)
        loaded = self._loaded_profile()
        from .profile import Profile
        edited = Profile(name=loaded.name, dir=loaded.dir, layers=loaded.layers,
                         patch_path=loaded.patch_path, patches=document,
                         skipped_bundles=loaded.skipped_bundles)
        effective_patches = read_profile_patches(
            "miniharness", edited, home=self._editor._home, overlays=None)
        if buffer == before:
            return False
        _write_atomic(path, buffer)
        try:
            reconcile_profile_patches(
                self.ctx, effective_patches, bin_name="miniharness",
                required_ids=[patch_id] if enabled else None)
        except Exception:
            _write_atomic(path, before)
            reconcile_profile_patches(
                self.ctx,
                read_profile_patches("miniharness", loaded, home=self._editor._home,
                                     overlays=None),
                bin_name="miniharness")
            raise
        return True

    @staticmethod
    def _find_patch_row(document: list, patch_id: str, module_name: str) -> int:
        for index in range(len(document) - 1, -1, -1):
            row = document[index]
            if not isinstance(row, dict):
                continue
            if row.get("id") != patch_id or "insert" in row:
                continue
            if "name" not in row and "module" not in row:
                return index
            if row.get("name") == module_name or row.get("module") == module_name:
                return index
        return -1


def install_plugin_manager(ctx: Context, config_editor: ConfigEditor) -> PluginManager:
    """幂等装配 `ctx.pluginManager`（须在 `install_config_editor` 之后）。"""
    existing = ctx.get("pluginManager")
    if existing is not None:
        return existing
    return PluginManager(ctx, config_editor)
