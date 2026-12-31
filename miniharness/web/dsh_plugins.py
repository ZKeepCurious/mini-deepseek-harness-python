"""`/plugins` 客户端 bundle 路由（对齐 `dsh-client-modules` `fetchBundle` 的 combo 键）。"""
from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import unquote

from .dsh_boot import OfficialDshBoot, load_official_boot

_IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
_PACKAGE_ASSET_PATH = re.compile(
    r"^/plugins/(@[^/]+/[^/]+|[^@/][^/]*)/assets/(.*)$"
)

_PACKAGE_ASSET_MEDIA_TYPES: dict[str, str] = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
}


def _package_asset_content_type(asset_path: str) -> str:
    lower = asset_path.lower()
    for ext, media in _PACKAGE_ASSET_MEDIA_TYPES.items():
        if lower.endswith(ext):
            return media
    return "application/octet-stream"


def plugin_resource_key(pathname: str, query: str) -> str:
    """组合 upstream `pathname + search` 资源键（combo 的 `??` 会被 URL 解析进 query）。"""
    if "??" in pathname:
        return pathname if not query else f"{pathname}?{query.lstrip('?')}"
    root = pathname if pathname.endswith("/") else f"{pathname}/"
    if root == "/plugins/" and query:
        body = query.lstrip("?")
        if body.startswith("@"):
            return f"/plugins/??{body}"
        if body.startswith("??"):
            return f"/plugins/{body}"
    if query:
        return f"{pathname}?{query.lstrip('?')}"
    return pathname


def _read_file(path: str) -> bytes:
    with open(path, "rb") as handle:
        return handle.read()


def _serve_route(route: dict[str, Any]) -> bytes:
    kind = route["kind"]
    if kind == "file":
        return _read_file(route["path"])
    if kind == "concat":
        parts = [_read_file(path) for path in route["paths"]]
        return b";\n".join(parts)
    raise ValueError(f"unknown plugin route kind {kind!r}")


def _serve_package_asset(boot: OfficialDshBoot, package_name: str, asset_path: str) -> bytes | None:
    assets = boot.routes.get("__package_assets__", {})
    package_assets = assets.get(package_name)
    if not package_assets:
        return None
    normalized = asset_path.replace("\\", "/").lstrip("/")
    parts = [segment for segment in normalized.split("/") if segment not in ("", ".")]
    if not parts or ".." in parts:
        return None
    rel = package_assets.get("/".join(parts))
    if rel is None:
        return None
    return _read_file(rel)


def serve_plugins(
    method: str,
    pathname: str,
    query: str,
) -> tuple[int, dict[str, str], bytes] | None:
    """回答 GET/HEAD `/plugins/*`；非 plugins 前缀或 boot 未加载时返回 None。"""
    if not pathname.startswith("/plugins"):
        return None
    boot = load_official_boot()
    if boot is None:
        return None
    if method not in ("GET", "HEAD"):
        return (405, {"content-type": "text/plain; charset=utf-8"}, b"method not allowed")

    asset_match = _PACKAGE_ASSET_PATH.match(pathname)
    if asset_match is not None:
        package_name = asset_match.group(1)
        asset_rel = unquote(asset_match.group(2))
        body = _serve_package_asset(boot, package_name, asset_rel)
        if body is None:
            return (404, {"content-type": "text/plain; charset=utf-8"}, b"not found")
        headers = {
            "content-type": _package_asset_content_type(asset_rel),
            "cache-control": _IMMUTABLE_CACHE,
            "x-content-type-options": "nosniff",
        }
        if headers["content-type"] == "image/svg+xml":
            headers["content-security-policy"] = "script-src 'none'"
        return (200, headers, b"" if method == "HEAD" else body)

    key = plugin_resource_key(pathname, query)
    route = boot.routes.get(key)
    if route is None and pathname != key:
        route = boot.routes.get(pathname)
    if route is None:
        return (404, {"content-type": "text/plain; charset=utf-8"}, b"not found")
    headers = {
        "content-type": route.get("content_type", "text/javascript; charset=utf-8"),
        "cache-control": _IMMUTABLE_CACHE,
    }
    if method == "HEAD":
        return (200, headers, b"")
    return (200, headers, _serve_route(route))