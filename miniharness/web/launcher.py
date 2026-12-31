"""web profile 启动器（FastAPI + uvicorn）。"""
from __future__ import annotations

import os
from typing import Any

from .auth import api_token_configured
from .deployment import WebDeploymentConfig, configure_web_deployment, current_web_deployment
from .host import is_loopback_host, is_wildcard_host
from .server import create_app

__all__ = [
    "assemble_web_api",
    "build_app",
    "ensure_web_profile_services",
    "resolve_web_bind",
    "run_web",
    "uvicorn_options",
    "validate_listen_host",
]


def ensure_web_profile_services(ctx: Any, *, home: str | None = None) -> None:
    """Cordis 组合条目被禁用或缺失时，补齐官方 Web GUI 工作区域服务（幂等）。

    用户 `cordis.yml` 若误将 `workspaces` / `workspace-controller` 标为
    `disabled: true`，`session/create` + `workspaceId` 与 `workspace/*` Remote
    会不可用；launcher 在装配 WebApi 前强制续装这两项。
    """
    from ..core.home_paths import resolve_dsh_home
    from ..workspace import install_workspaces
    from ..workspace_controller import install_workspace_controller

    resolved_home = home if home is not None else resolve_dsh_home()
    if ctx.get("workspaces") is None:
        install_workspaces(ctx, root=resolved_home)
    if ctx.get("workspaceController") is None:
        install_workspace_controller(ctx)


def uvicorn_options() -> dict[str, Any]:
    """Transport 级 WS：心跳 + permessage-deflate（可 env 关闭）。"""
    raw = os.environ.get("MINIHARNESS_WS_PER_MESSAGE_DEFLATE", "true").strip().lower()
    deflate = raw not in ("0", "false", "no", "off")
    return {
        "ws_ping_interval": 2.0,
        "ws_ping_timeout": 4.0,
        "ws_per_message_deflate": deflate,
    }


def validate_listen_host(host: str) -> str:
    """拒绝通配监听；非回环具体地址须配置 token（对齐 web/host + auth 纪律）。"""
    if is_wildcard_host(host):
        raise SystemExit(
            f"refusing to listen on wildcard host {host!r}; bind a specific address")
    if not is_loopback_host(host) and not api_token_configured():
        raise SystemExit(
            f"refusing to listen on non-loopback host {host!r} without MINIHARNESS_WEB_TOKEN")
    return host


def resolve_web_bind(*, host: str | None = None, port: int | None = None) -> tuple[str, int]:
    env_host = os.environ.get("MINIHARNESS_WEB_HOST")
    env_port = os.environ.get("MINIHARNESS_WEB_PORT")
    resolved_host = host or env_host or "127.0.0.1"
    if port is not None:
        resolved_port = port
    elif env_port is not None and env_port != "":
        resolved_port = int(env_port)
    else:
        resolved_port = 0
    return validate_listen_host(resolved_host), resolved_port


def build_app(api: Any):
    """`WebApi` → FastAPI 应用（unary + `/api/remote.mux`）。"""
    return create_app(api)


def assemble_web_api(
    ctx: Any,
    adapter: Any,
    *,
    tools: Any = None,
    roster: Any = None,
    cwd: str | None = None,
) -> Any:
    """web profile 生产装配：`WebApi` + 宿主 schedule 根（对齐 cli `_web_main`）。"""
    from ..core.home_paths import resolve_dsh_home
    from .api import WebApi

    home = resolve_dsh_home()
    schedule_root = os.path.join(home, "schedule")
    return WebApi(
        ctx,
        adapter,
        tools=tools,
        cwd=cwd or os.getcwd(),
        roster=roster,
        schedule_root=schedule_root,
    )


def run_web(
    api: Any,
    *,
    host: str | None = None,
    port: int | None = None,
    deployment: WebDeploymentConfig | None = None,
) -> None:
    import uvicorn

    if deployment is not None:
        configure_web_deployment(deployment)
    dep = current_web_deployment()
    bind_host, bind_port = resolve_web_bind(host=host, port=port)
    app = build_app(api)
    ssl_kw: dict[str, Any] = {}
    if dep.tls_certfile and dep.tls_keyfile:
        ssl_kw["ssl_certfile"] = dep.tls_certfile
        ssl_kw["ssl_keyfile"] = dep.tls_keyfile
    uvicorn.run(app, host=bind_host, port=bind_port, **uvicorn_options(), **ssl_kw)