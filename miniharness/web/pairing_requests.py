"""进程内配对请求（对齐 remote-connection/src/pairing-requests.ts 子集）。"""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from typing import Literal

PairingDecision = Literal["allow", "deny"]
PairingDecisionResult = Literal["approved", "denied", "unavailable"]


@dataclass
class PairingLimits:
    request_ttl_ms: int = 300_000
    max_requests: int = 32
    request_interval_ms: int = 1_000
    poll_interval_ms: int = 2_000


@dataclass
class _Record:
    id: str
    code: str
    secret: str
    authority: str
    source_ip: str | None
    expires_at: float
    outcome: Literal["pending", "approved", "denied"] = "pending"


class PairingRequests:
    def __init__(self, limits: PairingLimits | None = None):
        self._limits = limits or PairingLimits()
        self._records: dict[str, _Record] = {}
        self._next_creation_at = 0.0

    def create(self, authority: str, source_ip: str | None, *,
               request_id: str | None = None,
               secret: str | None = None) -> dict | None:
        self._prune()
        now = time.monotonic()
        if now < self._next_creation_at or len(self._records) >= self._limits.max_requests:
            return None
        request_id = request_id or secrets.token_urlsafe(16)
        secret = secret or secrets.token_urlsafe(32)
        alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
        while True:
            code = "".join(secrets.choice(alphabet) for _ in range(8))
            if all(record.code != code for record in self._records.values()):
                break
        record = _Record(
            id=request_id,
            code=code,
            secret=secret,
            authority=authority,
            source_ip=source_ip,
            expires_at=now + self._limits.request_ttl_ms / 1000.0,
        )
        self._records[record.id] = record
        self._next_creation_at = now + self._limits.request_interval_ms / 1000.0
        return {
            "id": record.id,
            "code": record.code,
            "authority": record.authority,
            "sourceIp": record.source_ip,
            "expiresInMs": int((record.expires_at - now) * 1000),
            "secret": record.secret,
            "pollIntervalMs": self._limits.poll_interval_ms,
        }

    def list(self) -> list[dict]:
        self._prune()
        now = time.monotonic()
        rows: list[dict] = []
        for record in self._records.values():
            if record.outcome != "pending":
                continue
            rows.append({
                "id": record.id,
                "code": record.code,
                "authority": record.authority,
                "sourceIp": record.source_ip,
                "expiresInMs": max(0, int((record.expires_at - now) * 1000)),
            })
        return rows

    def decide(self, request_id: str, decision: PairingDecision) -> PairingDecisionResult:
        self._prune()
        record = self._records.get(request_id)
        if record is None:
            return "unavailable"
        if record.outcome == "pending":
            record.outcome = "approved" if decision == "allow" else "denied"
        if record.outcome == "approved":
            return "approved"
        if record.outcome == "denied":
            return "denied"
        return "unavailable"

    def clear(self) -> None:
        self._records.clear()

    def _prune(self) -> None:
        now = time.monotonic()
        expired = [key for key, record in self._records.items()
                   if record.expires_at <= now]
        for key in expired:
            del self._records[key]