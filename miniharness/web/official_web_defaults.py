"""当工作区内存在官方 dist + boot manifest 时，为 web profile 设置默认 env。"""
from __future__ import annotations

import os


def apply_official_web_defaults() -> None:
    """不覆盖调用方已设置的 `MINIHARNESS_*`。"""
    if os.environ.get("MINIHARNESS_WEBUI_DIST"):
        return
    mini_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    workspace = os.environ.get("MINIHARNESS_WORKSPACE_ROOT")
    if workspace:
        workspace = os.path.abspath(workspace)
    else:
        workspace = os.path.abspath(os.path.join(mini_root, ".."))
    dsh_root = os.environ.get("MINIHARNESS_DSH_ROOT") or os.path.join(workspace, "deepseek-harness")
    dist_dir = os.path.join(dsh_root, "apps", "web", "dist")
    dist_index = os.path.join(dist_dir, "index.html")
    manifest = os.environ.get("MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST") or os.path.join(
        mini_root, ".official-dsh", "boot-manifest.json",
    )
    if not os.path.isfile(dist_index) or not os.path.isfile(manifest):
        return
    os.environ.setdefault("MINIHARNESS_WEBUI_DIST", dist_dir)
    os.environ.setdefault("MINIHARNESS_OFFICIAL_DSH_BOOT", "1")
    os.environ.setdefault("MINIHARNESS_DSH_ROOT", dsh_root)
    os.environ.setdefault("MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST", manifest)
    os.environ.setdefault("MINIHARNESS_WORKSPACE_ROOT", workspace)