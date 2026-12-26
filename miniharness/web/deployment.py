"""Web 宿主对外部署配置：公开 URL、受信主机、TLS 材料。"""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from urllib.parse import urlsplit

from .host import is_loopback_host

__all__ = [
    "WebDeploymentConfig",
    "configure_web_deployment",
    "current_web_deployment",
    "hostname_trusted",
    "public_url_deployment_state",
    "reset_web_deployment_for_tests",
    "validate_tls_files",
]

_PUBLIC_URL_ENV = "MINIHARNESS_WEB_PUBLIC_URL"
_TRUSTED_HOSTS_ENV = "MINIHARNESS_WEB_TRUSTED_HOSTS"
_TLS_CERT_ENV = "MINIHARNESS_WEB_TLS_CERT"
_TLS_KEY_ENV = "MINIHARNESS_WEB_TLS_KEY"

_active: WebDeploymentConfig | None = None


def reset_web_deployment_for_tests() -> None:
    global _active
    _active = None


def configure_web_deployment(config: WebDeploymentConfig) -> None:
    global _active
    validate_tls_files(config)
    _active = config


def current_web_deployment() -> WebDeploymentConfig:
    if _active is not None:
        return _active
    return WebDeploymentConfig.from_env()


@dataclass(frozen=True)
class WebDeploymentConfig:
    public_url: str | None
    trusted_hosts: frozenset[str]
    tls_certfile: str | None
    tls_keyfile: str | None

    @classmethod
    def from_env(cls) -> WebDeploymentConfig:
        public = os.environ.get(_PUBLIC_URL_ENV)
        public = public.strip() if public else None
        trusted_raw = os.environ.get(_TRUSTED_HOSTS_ENV, "")
        trusted = _parse_trusted_hosts_csv(trusted_raw)
        cert = _env_path(_TLS_CERT_ENV)
        key = _env_path(_TLS_KEY_ENV)
        return cls(
            public_url=public or None,
            trusted_hosts=trusted,
            tls_certfile=cert,
            tls_keyfile=key,
        )

    def with_cli_overrides(
        self,
        *,
        public_url: str | None = None,
        trusted_hosts: tuple[str, ...] = (),
        tls_certfile: str | None = None,
        tls_keyfile: str | None = None,
    ) -> WebDeploymentConfig:
        merged_trusted = set(self.trusted_hosts)
        for host in trusted_hosts:
            merged_trusted.add(_normalize_trusted_host(host))
        pu = public_url if public_url is not None else self.public_url
        cert = tls_certfile if tls_certfile is not None else self.tls_certfile
        key = tls_keyfile if tls_keyfile is not None else self.tls_keyfile
        return replace(
            self,
            public_url=pu,
            trusted_hosts=frozenset(merged_trusted),
            tls_certfile=cert,
            tls_keyfile=key,
        )

    def advertised_url(self) -> str:
        if self.public_url:
            return self.public_url
        return "http://127.0.0.1/"


def _env_path(name: str) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped or None


def _parse_trusted_hosts_csv(raw: str) -> frozenset[str]:
    if not raw.strip():
        return frozenset()
    parts = [p.strip() for p in raw.split(",")]
    return frozenset(_normalize_trusted_host(p) for p in parts if p)


def _normalize_trusted_host(value: str) -> str:
    host = value.strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1].lower()
    return host


def hostname_trusted(hostname: str, trusted: frozenset[str]) -> bool:
    if not trusted:
        return True
    lowered = _normalize_trusted_host(hostname)
    if lowered in trusted:
        return True
    for entry in trusted:
        if entry.startswith("*."):
            suffix = entry[1:]
            if lowered.endswith(suffix) and lowered != entry[2:]:
                return True
    return False


def _hostname_from_url(url: str) -> str:
    root = urlsplit(url)
    return root.hostname or ""


def public_url_deployment_state(
    url: str,
    *,
    token_configured: bool,
    trusted_hosts: frozenset[str],
) -> tuple[str, bool]:
    """返回 (availability, login_url_allowed)。"""
    hostname = _hostname_from_url(url)
    lowered = hostname.lower()
    if lowered.endswith(".localhost") or hostname in ("[::]", "0.0.0.0", "::"):
        return "unreachable-host", False
    if lowered in ("localhost", "::1"):
        loopback = True
    else:
        try:
            loopback = is_loopback_host(hostname)
        except ValueError:
            loopback = lowered.startswith("127.")
    if loopback:
        return "unreachable-host", token_configured
    if not token_configured:
        return "untrusted-host", False
    if not hostname_trusted(hostname, trusted_hosts):
        return "untrusted-host", False
    return "available", True


def validate_tls_files(config: WebDeploymentConfig) -> None:
    cert = config.tls_certfile
    key = config.tls_keyfile
    if cert is None and key is None:
        return
    if cert is None or key is None:
        raise SystemExit(
            "TLS requires both certificate and private key "
            "(--tls-cert and --tls-key, or "
            f"{_TLS_CERT_ENV} and {_TLS_KEY_ENV})")
    if not os.path.isfile(cert):
        raise SystemExit(f"TLS certificate file not found: {cert!r}")
    if not os.path.isfile(key):
        raise SystemExit(f"TLS private key file not found: {key!r}")