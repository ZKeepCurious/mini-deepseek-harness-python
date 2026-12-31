"""官方面 boot 桥 HTTP 冒烟（dist + manifest 齐备时；无则 skip）。"""
import json
import os
import unittest
from pathlib import Path

from miniharness.web.dsh_boot import load_official_boot
from miniharness.web.dsh_plugins import serve_plugins
from miniharness.web.frontend import DIST_INDEX, resolve_dist_root, serve_static

_REPO = Path(__file__).resolve().parents[1]
_DEFAULT_MANIFEST = _REPO / ".official-dsh" / "boot-manifest.json"


def _dist_dir() -> Path:
    return Path(resolve_dist_root())


def _manifest_path() -> Path | None:
    explicit = os.environ.get("MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST")
    if explicit:
        path = Path(explicit)
        return path if path.is_file() else None
    if _DEFAULT_MANIFEST.is_file():
        return _DEFAULT_MANIFEST
    return None


@unittest.skipUnless(
    _dist_dir().is_dir() and (_dist_dir() / DIST_INDEX).is_file(),
    "upstream web dist not present (set MINIHARNESS_WEBUI_DIST)",
)
@unittest.skipUnless(_manifest_path() is not None, "boot-manifest.json missing (run compose_dsh_boot.mjs)")
class OfficialWebSmokeTest(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.copy()
        os.environ["MINIHARNESS_OFFICIAL_DSH_BOOT"] = "1"
        manifest = _manifest_path()
        self.assertIsNotNone(manifest)
        os.environ["MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST"] = str(manifest)
        import miniharness.web.dsh_boot as dsh_boot

        dsh_boot._CACHED_BOOT = False
        self.boot = load_official_boot()
        self.assertIsNotNone(self.boot)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        import miniharness.web.dsh_boot as dsh_boot

        dsh_boot._CACHED_BOOT = False

    def test_index_html_served(self):
        status, headers, _ = serve_static("/", str(_dist_dir()), DIST_INDEX)
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])

    def test_bootstrap_combo_route(self):
        assert self.boot is not None
        batches = self.boot.graph.get("batches") or []
        bootstrap = next((b for b in batches if b.get("phase") == "bootstrap"), None)
        self.assertIsNotNone(bootstrap, "graph has no bootstrap batch")
        url = bootstrap["url"]
        pathname = "/" + url.split("?", 1)[0] if not url.startswith("/") else url.split("?", 1)[0]
        query = ""
        if "?" in url:
            query = url.split("?", 1)[1]
        served = serve_plugins("GET", pathname, query)
        self.assertIsNotNone(served, f"combo not in manifest: {url}")
        status, _, body = served
        self.assertEqual(status, 200)
        self.assertGreater(len(body), 1000)

    def test_sample_package_asset_if_indexed(self):
        assert self.boot is not None
        assets_root = self.boot.routes.get("__package_assets__")
        if not assets_root:
            self.skipTest("manifest has no __package_assets__ (re-run compose_dsh_boot.mjs)")
        package_name = next(iter(assets_root))
        rel_path = next(iter(assets_root[package_name]))
        pathname = f"/plugins/{package_name}/assets/{rel_path}"
        served = serve_plugins("GET", pathname, "")
        self.assertIsNotNone(served)
        status, headers, body = served
        self.assertEqual(status, 200, pathname)
        self.assertIn("content-type", headers)
        self.assertGreater(len(body), 0)


class OfficialWebSmokeWithoutHttpTest(unittest.TestCase):
    def test_manifest_json_shape_when_present(self):
        path = _manifest_path()
        if path is None:
            self.skipTest("no manifest")
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("graph", raw)
        self.assertIn("routes", raw)
        self.assertIn("pluginCount", raw)


if __name__ == "__main__":
    unittest.main()