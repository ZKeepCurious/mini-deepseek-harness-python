"""官方 DSH boot 桥：injections + /plugins 路由键。"""
import json
import os
import tempfile
import unittest

from miniharness.web.dsh_boot import (
    OfficialDshBoot,
    S2_EXCLUDED_OFFICIAL_WEB_CLIENT_PLUGINS,
    boot_injections,
    load_official_boot,
)
from miniharness.web.dsh_plugins import plugin_resource_key, serve_plugins
from miniharness.web.index_inject import render_index_injections


class PluginResourceKeyTest(unittest.TestCase):
    def test_combo_url_starlette_split(self):
        key = plugin_resource_key(
            "/plugins/",
            "?@deepseek-ai/dsh-client-modules/client.js&rev=4b6581ef",
        )
        self.assertEqual(
            key,
            "/plugins/??@deepseek-ai/dsh-client-modules/client.js&rev=4b6581ef",
        )

    def test_chunk_url(self):
        key = plugin_resource_key(
            "/plugins/@deepseek-ai/dsh-client-web/client.js",
            "rev=abc",
        )
        self.assertEqual(key, "/plugins/@deepseek-ai/dsh-client-web/client.js?rev=abc")


class DshBootBridgeTest(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.copy()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        import miniharness.web.dsh_boot as dsh_boot

        dsh_boot._CACHED_BOOT = False

    def test_s2_excluded_client_plugin_ids(self):
        self.assertIn("@deepseek-ai/dsh-cordis-client-runner", S2_EXCLUDED_OFFICIAL_WEB_CLIENT_PLUGINS)
        self.assertIn("@deepseek-ai/dsh-client-ui-cordis", S2_EXCLUDED_OFFICIAL_WEB_CLIENT_PLUGINS)

    def test_boot_injections_order(self):
        graph = {
            "rev": "g",
            "entries": [],
            "batches": [
                {
                    "phase": "bootstrap",
                    "url": "plugins/??@deepseek-ai/dsh-client-modules/client.js&rev=b",
                    "rev": "b",
                    "entries": ["@deepseek-ai/dsh-client-modules"],
                },
                {
                    "phase": "application",
                    "url": "plugins/??@deepseek-ai/dsh-client-web/client.js&rev=a",
                    "rev": "a",
                    "entries": ["@deepseek-ai/dsh-client-web"],
                },
            ],
        }
        rows = boot_injections(graph)
        kinds = [row["kind"] for row in rows]
        self.assertEqual(kinds[0], "script")
        self.assertIn("script-preload", kinds)
        self.assertEqual(rows[-1]["kind"], "global")

    def test_manifest_load_and_serve(self):
        with tempfile.TemporaryDirectory() as dist:
            bundle_a = os.path.join(dist, "a.js")
            bundle_b = os.path.join(dist, "b.js")
            with open(bundle_a, "wb") as handle:
                handle.write(b"console.log('a')")
            with open(bundle_b, "wb") as handle:
                handle.write(b"console.log('b')")
            batch_url = "plugins/??@scope/pkg/client.js&rev=fx"
            manifest = {
                "graph": {
                    "rev": "fx",
                    "entries": [],
                    "batches": [
                        {
                            "phase": "bootstrap",
                            "url": batch_url,
                            "rev": "fx",
                            "entries": ["@scope/pkg"],
                        },
                    ],
                },
                "routes": {
                    f"/{batch_url}": {"kind": "concat", "paths": [bundle_a, bundle_b]},
                },
            }
            manifest_path = os.path.join(dist, "boot-manifest.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                json.dump(manifest, handle)

            os.environ["MINIHARNESS_OFFICIAL_DSH_BOOT"] = "1"
            os.environ["MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST"] = manifest_path

            loaded = load_official_boot()
            self.assertIsInstance(loaded, OfficialDshBoot)

            served = serve_plugins("GET", f"/{batch_url}", "")
            self.assertIsNotNone(served)
            status, headers, body = served
            self.assertEqual(status, 200)
            self.assertIn(b"console.log('a')", body)
            self.assertIn(b"console.log('b')", body)

            html = render_index_injections(
                "<html><head></head><body></body></html>",
                boot_injections(manifest["graph"]),
            )
            self.assertIn("__DSH_BOOT__", html)

    def test_package_assets_route(self):
        with tempfile.TemporaryDirectory() as dist:
            svg_path = os.path.join(dist, "icon-abc.svg")
            with open(svg_path, "wb") as handle:
                handle.write(b"<svg xmlns='http://www.w3.org/2000/svg'/>")
            manifest_path = os.path.join(dist, "boot-manifest.json")
            manifest = {
                "graph": {"rev": "x", "entries": [], "batches": []},
                "routes": {
                    "__package_assets__": {
                        "@scope/ui-demo": {
                            "icons/mark-abc.svg": svg_path,
                        },
                    },
                },
            }
            with open(manifest_path, "w", encoding="utf-8") as handle:
                json.dump(manifest, handle)
            os.environ["MINIHARNESS_OFFICIAL_DSH_BOOT"] = "1"
            os.environ["MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST"] = manifest_path
            import miniharness.web.dsh_boot as dsh_boot

            dsh_boot._CACHED_BOOT = False

            served = serve_plugins(
                "GET",
                "/plugins/@scope/ui-demo/assets/icons/mark-abc.svg",
                "",
            )
            self.assertIsNotNone(served)
            status, headers, body = served
            self.assertEqual(status, 200)
            self.assertEqual(headers["content-type"], "image/svg+xml")
            self.assertIn(b"<svg", body)
            self.assertEqual(headers.get("content-security-policy"), "script-src 'none'")


if __name__ == "__main__":
    unittest.main()