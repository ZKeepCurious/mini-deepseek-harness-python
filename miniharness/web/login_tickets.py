"""单服务持有的浏览器登录邀请（对齐 remote-connection/src/login-tickets.ts）。"""
from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from .remote_connection_errors import RemoteConnectionError

RemoteLoginState = Literal["none", "pending", "used", "expired", "cancelled", "replaced"]


@dataclass
class _Pending:
    id: str
    expires_at: float
    digest: bytes


@dataclass
class _Terminal:
    id: str
    expires_at: float
    kind: Literal["used", "expired", "cancelled"]


class LoginTickets:
    def __init__(self) -> None:
        self._ticket: _Pending | _Terminal | None = None

    def create(self, root: str, lifetime_ms: int) -> dict:
        token = secrets.token_urlsafe(32)
        ticket_id = str(uuid.uuid4())
        expires_at = time.monotonic() + lifetime_ms / 1000.0
        url = self._qr_url(root, token)
        if len(url.encode("utf-8")) > 2331:
            raise RemoteConnectionError(
                "remote-connection/url-too-long",
                "The application URL exceeds QR code capacity.",
                {},
            )
        self._ticket = _Pending(
            id=ticket_id, expires_at=expires_at, digest=_digest(token))
        return {"id": ticket_id, "url": url, "lifetimeMs": lifetime_ms}

    def state(self, ticket_id: str | None) -> RemoteLoginState:
        if ticket_id is None:
            return "none"
        self._expire()
        ticket = self._ticket
        if ticket is None:
            return "replaced"
        if ticket.id != ticket_id:
            return "replaced"
        if isinstance(ticket, _Pending):
            return "pending"
        return ticket.kind

    def cancel(self, ticket_id: str) -> None:
        self._expire()
        ticket = self._ticket
        if isinstance(ticket, _Pending) and ticket.id == ticket_id:
            self._ticket = _Terminal(
                id=ticket_id, expires_at=ticket.expires_at, kind="cancelled")

    def consume(self, token: str) -> bool:
        self._expire()
        ticket = self._ticket
        if not isinstance(ticket, _Pending):
            return False
        digest = _digest(token)
        if not secrets.compare_digest(ticket.digest, digest):
            return False
        self._ticket = _Terminal(
            id=ticket.id, expires_at=ticket.expires_at, kind="used")
        return True

    def dispose(self) -> None:
        self._ticket = None

    def _expire(self) -> None:
        ticket = self._ticket
        if isinstance(ticket, _Pending) and time.monotonic() >= ticket.expires_at:
            self._ticket = _Terminal(
                id=ticket.id, expires_at=ticket.expires_at, kind="expired")

    @staticmethod
    def _qr_url(root: str, token: str) -> str:
        parts = urlsplit(root)
        path = parts.path
        if not path.endswith("/"):
            path += "/"
        return urlunsplit((
            parts.scheme, parts.netloc, path,
            "login=qr", token))


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()