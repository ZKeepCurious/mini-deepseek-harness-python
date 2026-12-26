"""D4：``packages/api`` 外 TypertRemoteService 与 mini 的差集门控。

未实现 endpoint 登记于 ``fixtures/outside_api_remote_gaps.txt``；按簇处置（非清零）
见 ``status/mini-harness/040-remote-outside-api-disposition.md``。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from miniharness.core.scope import Context
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi

_DSH_PACKAGES = Path(__file__).resolve().parents[2] / "deepseek-harness" / "packages"
_API_PREFIX = _DSH_PACKAGES / "api"
_GAPS_FILE = Path(__file__).resolve().parent / "fixtures" / "outside_api_remote_gaps.txt"


def _load_known_gaps() -> frozenset[str]:
    """域外 Remote 尚未在 mini 落地（闭合一项从 fixtures 删一行）。"""
    lines = _GAPS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip() for line in lines if line.strip())


_KNOWN_MINI_GAPS = _load_known_gaps()


def _parse_namespace(class_body: str) -> str | None:
    super_match = re.search(
        r"super\s*\(\s*ctx\s*,\s*['\"]([^'\"]+)['\"]"
        r"(?:\s*,\s*\{[^}]*namespace\s*:\s*['\"]([^'\"]+)['\"])?",
        class_body,
        re.DOTALL,
    )
    if super_match is None:
        return None
    explicit = super_match.group(2)
    if explicit:
        return explicit
    return super_match.group(1)


def _parse_remotes_in_class(class_body: str, namespace: str) -> set[str]:
    endpoints: set[str] = set()
    for match in re.finditer(r"@Remote(?:\(([^)]*)\))?", class_body):
        arg = (match.group(1) or "").strip()
        method: str | None = None
        if not arg:
            # 裸 @Remote：下一个可解析的 function 名
            tail = class_body[match.end():]
            func_match = re.search(
                r"(?:async\s+)?(?:async\s+\*)?\s*(\w+)\s*\(",
                tail,
            )
            if func_match:
                method = func_match.group(1)
        elif arg.startswith(("'", '"')):
            method = arg.strip("'\"")
        else:
            name_match = re.search(r"name\s*:\s*['\"]([^'\"]+)['\"]", arg)
            if name_match:
                method = name_match.group(1)
        if method:
            endpoints.add(f"{namespace}/{method}")
    return endpoints


def _extract_remote_service_classes(text: str) -> list[tuple[str, str]]:
    """返回 [(namespace, class_body), ...]。"""
    found: list[tuple[str, str]] = []
    for class_match in re.finditer(
            r"export\s+(?:default\s+)?class\s+(\w+)\s+extends\s+TypertRemoteService[^{]*\{",
            text):
        start = class_match.end() - 1
        depth = 0
        index = start
        while index < len(text):
            char = text[index]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    body = text[start:index + 1]
                    namespace = _parse_namespace(body)
                    if namespace:
                        found.append((namespace, body))
                    break
            index += 1
    return found


def _outside_api_remote_source_files() -> list[Path]:
    """仅扫描声明 TypertRemoteService 的源文件（避免全树 rglob）。"""
    if not _DSH_PACKAGES.is_dir():
        return []
    found: list[Path] = []
    for group in sorted(_DSH_PACKAGES.iterdir()):
        if not group.is_dir() or group.name == "api":
            continue
        for pkg in sorted(group.iterdir()):
            src = pkg / "src"
            if not src.is_dir():
                continue
            for path in sorted(src.rglob("*.ts")):
                parts = {part.lower() for part in path.parts}
                if "tests" in parts or path.name.endswith(".spec.ts"):
                    continue
                found.append(path)
    return found


def upstream_outside_api_remote_endpoints() -> set[str]:
    endpoints: set[str] = set()
    for path in _outside_api_remote_source_files():
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if "extends TypertRemoteService" not in text:
            continue
        for namespace, body in _extract_remote_service_classes(text):
            endpoints |= _parse_remotes_in_class(body, namespace)
    return endpoints


class WebRemoteOutsideApiDiffTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="web-remote-outside-api-diff")
        self.addCleanup(self.ctx.dispose)
        self.api = WebApi(self.ctx, FakeLlmAdapter())

    def test_mini_covers_upstream_outside_api_remotes_modulo_known_gaps(self):
        upstream = upstream_outside_api_remote_endpoints()
        if not upstream:
            self.skipTest(f"upstream packages tree missing: {_DSH_PACKAGES}")
        mini_unary = set(self.api.ROUTES)
        mini_streams = set(self.api.gateway.stream_kinds())
        mini_streams.discard("$events")
        mini = mini_unary | mini_streams
        missing = sorted(upstream - mini - _KNOWN_MINI_GAPS)
        self.assertEqual(
            missing,
            [],
            f"unexpected upstream outside-api remotes missing in mini: {missing}",
        )
        stale_gaps = sorted(_KNOWN_MINI_GAPS - (upstream - mini))
        self.assertEqual(
            stale_gaps,
            [],
            f"stale gap registry (now implemented): {stale_gaps}",
        )


if __name__ == "__main__":
    unittest.main()