"""远程浏览器登录与配对（对齐 packages/client/remote-connection/src/index.ts）。"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlencode, urlsplit

from ..core.scope import Context, Service
from ..invocation_context import current_invocation
from .auth import resolve_web_token
from .deployment import current_web_deployment, public_url_deployment_state
from .login_tickets import LoginTickets
from .pairing_requests import PairingLimits, PairingRequests
from .remote_connection_errors import RemoteConnectionError

__all__ = ["RemoteConnection", "install_remote_connection"]


@dataclass(frozen=True)
class RemoteConnectionConfig:
    ticket_lifetime_ms: int = 120_000
    poll_interval_ms: int = 1_000
    pairing: PairingLimits | None = None


class RemoteConnection(Service):
    provide = "remoteConnection"

    def __init__(self, ctx: Context, config: RemoteConnectionConfig | None = None):
        super().__init__(ctx, "remoteConnection")
        config = config or RemoteConnectionConfig()
        self._config = config
        pairing_limits = config.pairing or PairingLimits()
        if pairing_limits.request_ttl_ms <= pairing_limits.poll_interval_ms:
            raise ValueError(
                "remote-connection: pairing.requestTtlMs must exceed pairing.pollIntervalMs")
        self._tickets = LoginTickets()
        self._pairing = PairingRequests(pairing_limits)

    def status(self, ticket_id: str | None) -> dict:
        self._require_owner()
        deployment = self._deployment()
        return {
            **deployment,
            "ticket": self._tickets.state(ticket_id),
            "pollIntervalMs": self._config.poll_interval_ms,
        }

    def create(self) -> dict:
        self._require_owner()
        base = self._login_base_url()
        return self._tickets.create(base, self._config.ticket_lifetime_ms)

    def login_url(self) -> str:
        self._require_owner()
        token = resolve_web_token()
        if token is None:
            raise RemoteConnectionError(
                "remote-connection/token-unavailable",
                "Token login is not enabled for this Host.",
                {},
            )
        deployment = self._deployment()
        if not deployment["loginUrlAllowed"]:
            raise RemoteConnectionError(
                "remote-connection/unavailable",
                "Configure a reachable, trusted URL before signing in remotely.",
                {"reason": deployment["availability"]},
            )
        parts = urlsplit(deployment["url"])
        query = urlencode({"token": token})
        return f"{parts.scheme}://{parts.netloc}{parts.path or '/'}?{query}"

    def cancel(self, ticket_id: str) -> str:
        self._require_owner()
        self._tickets.cancel(ticket_id)
        return self._tickets.state(ticket_id)

    def pairing_requests(self) -> dict:
        self._require_owner()
        return {
            "requests": self._pairing.list(),
            "pollIntervalMs": (self._config.pairing or PairingLimits()).poll_interval_ms,
        }

    def decide_pairing(self, request_id: str, decision: str) -> str:
        self._require_owner()
        if decision not in ("allow", "deny"):
            raise ValueError(f"invalid pairing decision: {decision!r}")
        return self._pairing.decide(request_id, decision)

    def consume_qr_token(self, token: str) -> bool:
        """匿名登录路由消费邀请（供未来 HTTP 面调用）。"""
        return self._tickets.consume(token)

    # ---------- 内部 ----------

    def _require_owner(self) -> None:
        inv = current_invocation()
        if inv is None:
            return
        kind = inv.principal.get("kind")
        if kind not in (None, "owner"):
            raise RemoteConnectionError(
                "remote-connection/owner-required",
                "Only an authenticated owner can authorize browser access.",
                {},
            )

    def _advertised_url(self) -> str:
        supplier = self.ctx.get("webAdvertisedUrl")
        if callable(supplier):
            return supplier()
        return current_web_deployment().advertised_url()

    def _deployment(self) -> dict:
        url = self._advertised_url()
        token_login = resolve_web_token() is not None
        availability, login_allowed = public_url_deployment_state(
            url,
            token_configured=token_login,
            trusted_hosts=current_web_deployment().trusted_hosts,
        )
        return {
            "url": url,
            "availability": availability,
            "loginUrlAllowed": login_allowed,
        }

    def _login_base_url(self) -> str:
        deployment = self._deployment()
        if deployment["availability"] != "available":
            raise RemoteConnectionError(
                "remote-connection/unavailable",
                "Configure a reachable, trusted URL before signing in remotely.",
                {"reason": deployment["availability"]},
            )
        return deployment["url"]


def _is_loopback_hostname(hostname: str) -> bool:
    host = hostname.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    lowered = host.lower()
    if lowered in ("localhost", "::1"):
        return True
    if lowered.startswith("127.") and _is_ipv4(host):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_ipv4(hostname: str) -> bool:
    try:
        return isinstance(ipaddress.ip_address(hostname), ipaddress.IPv4Address)
    except ValueError:
        return False


def install_remote_connection(
    ctx: Context,
    *,
    config: RemoteConnectionConfig | None = None,
    advertised_url: Callable[[], str] | None = None,
) -> RemoteConnection:
    existing = ctx.get("remoteConnection")
    if existing is not None:
        return existing
    if advertised_url is not None:
        ctx.provide("webAdvertisedUrl", advertised_url)
    return RemoteConnection(ctx, config)