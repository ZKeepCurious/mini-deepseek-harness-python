"""工作区内按名称/路径子串搜索（对齐 packages/api/workspace-files/src/search.ts 结果形状）。

载体：无独立 subprocess rg 时以 fs 目录遍历实现有界扫描；VCS 元数据目录恒排除。
"""
from __future__ import annotations

import os
import posixpath
from collections import deque
from typing import Any


def _workspace_relative(root_path: str, target_path: str) -> str:
    relative = os.path.relpath(target_path, root_path)
    return "" if relative == "." else relative.replace("\\", "/")

_VCS_NAMES = frozenset({".git", ".svn", ".hg", ".bzr", ".jj", ".sl"})


def _excluded(rel_path: str, name: str, excluded_paths: list) -> bool:
    for rule in excluded_paths:
        if not isinstance(rule, str) or rule == "":
            continue
        if "/" in rule:
            if rel_path == rule or rel_path.startswith(rule + "/"):
                return True
        elif name == rule:
            return True
    return False


def _hidden(name: str, include_hidden: bool) -> bool:
    if include_hidden:
        return False
    return name.startswith(".") or name in _VCS_NAMES


async def search_workspace_tree(
    fs: Any,
    *,
    root_target: Any,
    root_path: str,
    query: str,
    excluded_paths: list,
    include_hidden: bool,
    max_results: int,
    max_entries: int,
) -> dict:
    needle = query.lower()
    by_path = "/" in query
    matches: dict[str, dict] = {}
    scanned = 0
    incomplete = False
    queue: deque[Any] = deque([root_target])
    while queue and scanned < max_entries:
        target = queue.popleft()
        children = await fs.list_dir(target)
        for child in children:
            if scanned >= max_entries:
                incomplete = True
                break
            scanned += 1
            name = child.name
            child_target = child.target
            child_rel = _workspace_relative(root_path, fs.process_path(child_target))
            if _excluded(child_rel, name, excluded_paths):
                continue
            if _hidden(name, include_hidden):
                continue
            haystack = child_rel if by_path else name
            if needle in haystack.lower():
                matches[child_rel] = {"path": child_rel, "type": child.type}
                parent = posixpath.dirname(child_rel)
                while parent and parent not in ("", "."):
                    if parent not in matches:
                        matches[parent] = {"path": parent, "type": "directory"}
                    parent = posixpath.dirname(parent)
            if child.type == "directory":
                if fs.contains(root_target, child_target):
                    queue.append(child_target)
        if incomplete:
            break
    ordered = sorted(matches.values(), key=lambda row: (row["path"].count("/"), row["path"]))
    truncated = len(ordered) > max_results
    if truncated:
        ordered = ordered[:max_results]
    return {"matches": ordered, "truncated": truncated, "incomplete": incomplete}