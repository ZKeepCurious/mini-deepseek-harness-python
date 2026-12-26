"""web/deployment 公开 URL、受信主机与 TLS 配置。"""
import os
import tempfile
import unittest

from miniharness.web.deployment import (
    WebDeploymentConfig,
    configure_web_deployment,
    current_web_deployment,
    hostname_trusted,
    public_url_deployment_state,
    reset_web_deployment_for_tests,
    validate_tls_files,
)


class WebDeploymentTest(unittest.TestCase):
    def tearDown(self):
        reset_web_deployment_for_tests()

    def test_hostname_trusted_exact_and_wildcard(self):
        trusted = frozenset({"app.example.com", "*.internal.example"})
        self.assertTrue(hostname_trusted("app.example.com", trusted))
        self.assertTrue(hostname_trusted("App.EXAMPLE.com", trusted))
        self.assertTrue(hostname_trusted("node.internal.example", trusted))
        self.assertFalse(hostname_trusted("evil.example.com", trusted))

    def test_empty_trusted_allows_any_non_loopback_with_token(self):
        avail, login = public_url_deployment_state(
            "https://public.example.test/",
            token_configured=True,
            trusted_hosts=frozenset(),
        )
        self.assertEqual(avail, "available")
        self.assertTrue(login)

    def test_trusted_host_gate(self):
        trusted = frozenset({"mini.example.test"})
        avail, login = public_url_deployment_state(
            "https://mini.example.test/app/",
            token_configured=True,
            trusted_hosts=trusted,
        )
        self.assertEqual(avail, "available")
        self.assertTrue(login)
        avail2, login2 = public_url_deployment_state(
            "https://other.example.test/",
            token_configured=True,
            trusted_hosts=trusted,
        )
        self.assertEqual(avail2, "untrusted-host")
        self.assertFalse(login2)

    def test_loopback_public_url_unreachable_for_remote_login(self):
        avail, login = public_url_deployment_state(
            "http://127.0.0.1:8080/",
            token_configured=True,
            trusted_hosts=frozenset({"127.0.0.1"}),
        )
        self.assertEqual(avail, "unreachable-host")
        self.assertTrue(login)

    def test_tls_requires_pair(self):
        with self.assertRaises(SystemExit):
            validate_tls_files(
                WebDeploymentConfig(None, frozenset(), "/only-cert.pem", None))

    def test_tls_files_must_exist(self):
        with tempfile.NamedTemporaryFile(delete=False) as cert:
            cert.write(b"fake")
            cert_path = cert.name
        self.addCleanup(lambda: os.unlink(cert_path))
        with self.assertRaises(SystemExit):
            validate_tls_files(
                WebDeploymentConfig(
                    None, frozenset(), cert_path, "/no-such-key.pem"))

    def test_configure_sets_active(self):
        dep = WebDeploymentConfig(
            public_url="https://edge.example/",
            trusted_hosts=frozenset({"edge.example"}),
            tls_certfile=None,
            tls_keyfile=None,
        )
        configure_web_deployment(dep)
        self.assertEqual(current_web_deployment().public_url, "https://edge.example/")


if __name__ == "__main__":
    unittest.main()