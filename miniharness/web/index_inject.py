"""结构化 index 注入渲染（对齐 `packages/host/webserver/src/injections.ts`）。"""
from __future__ import annotations

import json
import re
from typing import Any, Literal

IndexInjectionPlacement = Literal["head", "body"]
IndexInjection = dict[str, Any]


def _escape_html_attribute(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _json_script_fragment(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c")


def _render_row(row: IndexInjection) -> tuple[IndexInjectionPlacement, str]:
    kind = row["kind"]
    if kind == "global":
        name = _json_script_fragment(row["name"])
        value = row.get("value")
        if value is None:
            assigned = "undefined"
        else:
            assigned = _json_script_fragment(value)
        return "head", f"<script>globalThis[{name}] = {assigned}</script>"
    if kind == "script":
        placement = row["placement"]
        return placement, f"<script>{row['text']}</script>"
    if kind == "script-src":
        placement = row["placement"]
        src = _escape_html_attribute(row["src"])
        return placement, f'<script src="{src}"></script>'
    if kind == "script-preload":
        src = _escape_html_attribute(row["src"])
        return "head", f'<link rel="preload" as="script" href="{src}">'
    if kind == "style":
        return "head", f"<style>{row['text']}</style>"
    if kind == "html":
        return row["placement"], row["html"]
    raise ValueError(f"webserver: unknown index injection row {json.dumps(row)}")


_HEAD_OPEN = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)
_BODY_OPEN = re.compile(r"<body(?:\s[^>]*)?>", re.IGNORECASE)

_READY_MARKUP = (
    "<script>(globalThis.__DSH_BOOT_READY__ ??= Promise.withResolvers()).resolve()</script>"
)


def render_index_injections(html: str, rows: list[IndexInjection]) -> str:
    """将 injection 表渲染进 index.html（head / body 开口之后，末尾 settle boot-ready）。"""
    head = ""
    body = ""
    for row in rows:
        placement, markup = _render_row(row)
        if placement == "head":
            head += markup
        else:
            body += markup
    body += _READY_MARKUP
    out = html
    if head:
        match = _HEAD_OPEN.search(out)
        if match is None:
            out = f"{head}{out}"
        else:
            at = match.end()
            out = f"{out[:at]}{head}{out[at:]}"
    if body:
        match = _BODY_OPEN.search(out)
        if match is None:
            out = f"{out}{body}"
        else:
            at = match.end()
            out = f"{out[:at]}{body}{out[at:]}"
    return out