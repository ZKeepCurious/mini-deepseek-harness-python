"""MCP 配置文件预览（确认前不启进程）。

对齐 experimental/client-ui-connectors 的 Claude Code / Kimi 导入：读用户指定
文件，逐项给出名称、来源、传输、禁用态与冲突；敏感字段只报已配置。
"""
from __future__ import annotations

import json
import os
from typing import Any

import yaml

from .types import SERVER_NAME_PATTERN

__all__ = [
    "preview_mcp_import",
]


def preview_mcp_import(path: str) -> dict:
    """解析一份 MCP 配置；不启动子进程、不写设置。"""
    if not isinstance(path, str) or not os.path.isabs(path):
        raise ValueError("mcp import path must be an absolute file path")
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    with open(path, encoding="utf-8") as handle:
        raw = handle.read()
    try:
        document = json.loads(raw)
    except json.JSONDecodeError:
        document = yaml.safe_load(raw)
    servers = _servers_of(document)
    seen: set[str] = set()
    entries: list[dict[str, Any]] = []
    for name, config in servers:
        item: dict[str, Any] = {
            "name": name,
            "source": path,
            "disabled": bool(config.get("disabled")) if isinstance(config, dict) else False,
        }
        if not isinstance(name, str) or SERVER_NAME_PATTERN.match(name) is None:
            item["unavailable"] = "invalid-name"
        elif name in seen:
            item["conflict"] = True
        else:
            seen.add(name)
        if isinstance(config, dict):
            item["transport"] = _transport_of(config)
            item["secrets"] = _secret_views(config)
        else:
            item["unavailable"] = "invalid-entry"
        entries.append(item)
    return {"path": path, "entries": entries}


def _servers_of(document: Any) -> list[tuple[str, Any]]:
    if not isinstance(document, dict):
        return []
    block = document.get("mcpServers")
    if block is None:
        block = document.get("servers")
    if not isinstance(block, dict):
        return []
    return list(block.items())


def _transport_of(config: dict) -> dict:
    if isinstance(config.get("command"), str):
        row: dict[str, Any] = {"kind": "stdio", "command": config["command"]}
        args = config.get("args")
        if isinstance(args, list):
            row["args"] = [str(item) for item in args]
        return row
    url = config.get("url")
    if isinstance(url, str):
        return {"kind": "http", "url": url}
    return {"kind": "unknown"}


def _secret_views(config: dict) -> list[dict]:
    views: list[dict] = []
    env = config.get("env")
    if isinstance(env, dict):
        for key, value in env.items():
            views.append({
                "path": ["env", str(key)],
                "set": isinstance(value, str) and value != "",
            })
    headers = config.get("headers")
    if isinstance(headers, dict):
        for key, value in headers.items():
            views.append({
                "path": ["headers", str(key)],
                "set": isinstance(value, str) and value != "",
            })
    return views
