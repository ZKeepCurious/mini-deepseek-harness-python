"""Web 组合条目：装配 `ctx.pluginRuntime`（SPR）。"""

from __future__ import annotations

import os
from typing import Any

from ...extensions.plugin_runtime import install_plugin_runtime


def apply(ctx: Any, allow_define: bool | None = None, approval: str | None = None,
          **config: Any) -> None:
    if allow_define is None:
        allow_define = os.environ.get("MINIHARNESS_PLUGIN_RUNTIME_DEFINE") == "1"
    if approval is None:
        raw = config.get("approval")
        approval = raw if isinstance(raw, str) else "ask"
    install_plugin_runtime(
        ctx,
        allow_define=bool(allow_define),
        c_approval=approval,
    )