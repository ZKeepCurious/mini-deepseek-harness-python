import json
import os
import tempfile
import unittest

from miniharness.mcp.import_config import preview_mcp_import
from miniharness.web.args import validate_args


class PreviewMcpImportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.abspath(self._tmp.name)

    def test_parses_claude_json_without_starting_processes(self):
        path = os.path.join(self.root, "claude.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({
                "mcpServers": {
                    "docs": {
                        "command": "uvx",
                        "args": ["mcp-server-fetch"],
                        "env": {"TOKEN": "secret"},
                    },
                    "bad name": {"url": "https://example.invalid/mcp"},
                },
            }, handle)
        preview = preview_mcp_import(path)
        self.assertEqual(preview["path"], path)
        names = [item["name"] for item in preview["entries"]]
        self.assertEqual(names[0], "docs")
        self.assertEqual(preview["entries"][0]["transport"]["kind"], "stdio")
        self.assertEqual(preview["entries"][0]["secrets"], [
            {"path": ["env", "TOKEN"], "set": True},
        ])
        self.assertNotIn('"secret"', json.dumps(preview))
        invalid = next(item for item in preview["entries"] if item["name"] == "bad name")
        self.assertEqual(invalid["unavailable"], "invalid-name")

    def test_parses_kimi_yaml_servers(self):
        path = os.path.join(self.root, "mcp.yaml")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(
                "servers:\n"
                "  wiki:\n"
                "    url: https://example.invalid/mcp\n"
                "    disabled: true\n"
                "    headers:\n"
                "      Authorization: Bearer x\n")
        preview = preview_mcp_import(path)
        entry = preview["entries"][0]
        self.assertEqual(entry["name"], "wiki")
        self.assertTrue(entry["disabled"])
        self.assertEqual(entry["transport"], {
            "kind": "http", "url": "https://example.invalid/mcp",
        })
        self.assertEqual(entry["secrets"], [
            {"path": ["headers", "Authorization"], "set": True},
        ])

    def test_rejects_relative_path(self):
        with self.assertRaises(ValueError):
            preview_mcp_import("relative.json")
        validate_args("mcpManager/previewImport",
                      {"path": os.path.join(self.root, "missing.json")})
