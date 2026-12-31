"""index 注入渲染（对齐 packages/host/webserver/src/injections.ts）。"""
import json
import unittest

from miniharness.web.index_inject import render_index_injections


class RenderIndexInjectionsTest(unittest.TestCase):
    def test_global_and_ready_tail(self):
        html = "<html><head></head><body><div id='root'></div></body></html>"
        rows = [{"kind": "global", "name": "__DSH_BOOT__", "value": {"rev": "x", "entries": []}}]
        out = render_index_injections(html, rows)
        self.assertIn('globalThis["__DSH_BOOT__"]', out)
        self.assertIn("__DSH_BOOT_READY__", out)
        self.assertLess(out.index("<head>") + len("<head>"), out.index('globalThis["__DSH_BOOT__"]'))
        self.assertLess(out.index("<body>") + len("<body>"), out.index("__DSH_BOOT_READY__"))

    def test_script_preload_escaped(self):
        html = "<html><head></head><body></body></html>"
        rows = [{"kind": "script-preload", "src": 'plugins/??a&rev=1"'}]
        out = render_index_injections(html, rows)
        self.assertIn("&quot;", out)
        self.assertNotIn('href="plugins/??a&rev=1"', out)


if __name__ == "__main__":
    unittest.main()