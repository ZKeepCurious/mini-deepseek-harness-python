"""web/host 谓词（对齐 upstream webserver.spec.ts 地址分类）。"""
from __future__ import annotations

import unittest

from miniharness.web.host import is_loopback_host, is_wildcard_host

_UPSTREAM_WILDCARD_SPELLINGS = (
    "0.0.0.0",
    "::",
    "::0",
    "0000::",
    "0::",
    "0:0:0:0:0:0:0:0",
    "::0.0.0.0",
    "::0.0.0.0%lo",
    "::%lo",
    "::ffff:0.0.0.0",
    "::ffff:0:0",
    "::ffff:0000:0000",
    "0:0:0:0:0:ffff:0:0",
    "0:0:0:0:0:ffff:0.0.0.0",
    "::ffff:0.0.0.0%eth0",
)

_UPSTREAM_LOOPBACK = (
    "127.0.0.1",
    "127.8.9.10",
    "127.5.5.5",
    "::1",
    "0:0:0:0:0:0:0:1",
    "::ffff:127.0.0.1",
    "::ffff:7f00:1",
    "::1%lo",
    "::0.0.0.1",
    "::0.0.0.1%lo",
)

_UPSTREAM_NON_LOOPBACK = (
    "10.1.2.3",
    "::ffff:10.1.2.3",
    "fd00::1",
    "fe80::1%lo",
    "::2",
    "::127.0.0.1",
    "::127.0.0.1%lo",
    "::0.0.0.2",
)


class WebHostPredicateTest(unittest.TestCase):
    def test_wildcard_spellings_match_upstream(self):
        for host in _UPSTREAM_WILDCARD_SPELLINGS:
            self.assertTrue(is_wildcard_host(host), host)
        for host in _UPSTREAM_NON_LOOPBACK + _UPSTREAM_LOOPBACK:
            if host not in _UPSTREAM_WILDCARD_SPELLINGS:
                self.assertFalse(is_wildcard_host(host), host)

    def test_loopback_spellings_match_upstream(self):
        for host in _UPSTREAM_LOOPBACK:
            self.assertTrue(is_loopback_host(host), host)
        for host in _UPSTREAM_NON_LOOPBACK:
            self.assertFalse(is_loopback_host(host), host)

    def test_non_literal_not_wildcard(self):
        for host in ("localhost", "example.com", "*", "[::]", "[fd00::1]", "10.1.2.3/8"):
            self.assertFalse(is_wildcard_host(host), host)


if __name__ == "__main__":
    unittest.main()