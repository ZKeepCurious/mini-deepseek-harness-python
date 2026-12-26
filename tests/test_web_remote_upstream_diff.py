"""D4：`packages/api/*` Remote 面与 mini 的差集门控（上游 index.ts `@Remote` 证据）。"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from miniharness.core.scope import Context
from miniharness.llm.fake import FakeLlmAdapter
from miniharness.web.api import WebApi

_DSH_API_ROOT = (
    Path(__file__).resolve().parents[2] / "deepseek-harness" / "packages" / "api"
)

# 040 对照已知、尚未在 mini 落地的 `packages/api` Remote（闭合一项删一项）。
_KNOWN_MINI_GAPS: frozenset[str] = frozenset()


def _remote_namespace(package_dir_name: str) -> str:
    if package_dir_name == "workspace-files":
        return "workspaceFiles"
    if package_dir_name == "remote-access":
        return "remoteAccess"
    if package_dir_name.endswith("-controller"):
        return package_dir_name[: -len("-controller")]
    return package_dir_name


def _parse_upstream_remotes(index_text: str, namespace: str) -> set[str]:
    endpoints: set[str] = set()
    lines = index_text.splitlines()
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.startswith("@Remote"):
            explicit: str | None = None
            quoted = re.search(r"@Remote\('([^']+)'\)", stripped)
            if quoted:
                explicit = quoted.group(1)
            func_index = index + 1
            while func_index < len(lines):
                probe = lines[func_index].strip()
                if probe == "" or probe.startswith("*") or probe.startswith("/**") or probe.startswith(
                        "*/") or probe.startswith("@") or probe.startswith("export"):
                    func_index += 1
                    continue
                break
            func_match = re.match(
                r"(?:async\s+)?(?:async\s+\*)?\s*(\w+)\s*\(",
                lines[func_index].strip(),
            )
            if func_match is None:
                index += 1
                continue
            method = explicit if explicit is not None else func_match.group(1)
            endpoints.add(f"{namespace}/{method}")
            index = func_index
        index += 1
    return endpoints


def upstream_api_remote_endpoints() -> set[str]:
    if not _DSH_API_ROOT.is_dir():
        return set()
    found: set[str] = set()
    for child in sorted(_DSH_API_ROOT.iterdir()):
        if not child.is_dir():
            continue
        index_path = child / "src" / "index.ts"
        if not index_path.is_file():
            continue
        text = index_path.read_text(encoding="utf-8")
        found |= _parse_upstream_remotes(text, _remote_namespace(child.name))
    return found


class WebRemoteUpstreamDiffTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(name="web-remote-upstream-diff")
        self.addCleanup(self.ctx.dispose)
        self.api = WebApi(self.ctx, FakeLlmAdapter())

    def test_mini_covers_upstream_api_remotes_modulo_known_gaps(self):
        upstream = upstream_api_remote_endpoints()
        if not upstream:
            self.skipTest(f"upstream api tree missing: {_DSH_API_ROOT}")
        mini_unary = set(self.api.ROUTES)
        mini_streams = set(self.api.gateway.stream_kinds())
        mini_streams.discard("$events")
        mini = mini_unary | mini_streams
        missing = sorted(upstream - mini - _KNOWN_MINI_GAPS)
        self.assertEqual(missing, [], f"unexpected upstream api remotes missing in mini: {missing}")
        stale_gaps = sorted(_KNOWN_MINI_GAPS - (upstream - mini))
        self.assertEqual(stale_gaps, [], f"stale gap registry (now implemented): {stale_gaps}")


if __name__ == "__main__":
    unittest.main()