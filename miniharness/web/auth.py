"""可选 web token 门（/api/* 全域；对齐上游 connection.requestRejection）。

未配置 `MINIHARNESS_WEB_TOKEN` 时不设门。已配置时 Bearer / `?token=` 必须匹配
owner token，或已登记的 peer access token（PeerRegistry）。
WS 升级被拒 = HTTP 401 后再断开（上游 rejectRemoteStreamUpgrade 同形）。
"""
from __future__ import annotations

import hmac
import os
import secrets
from typing import Any
from urllib.parse import parse_qs

__all__ = [
    "WEB_TOKEN_ENV",
    "TokenGateMiddleware",
    "api_token_configured",
    "authorize_api_request",
    "bearer_token_from_headers",
    "bearer_token_from_query",
    "extract_bearer",
    "provided_token",
    "query_token",
    "resolve_gateway_peer",
    "resolve_web_token",
    "token_matches",
]

WEB_TOKEN_ENV = "MINIHARNESS_WEB_TOKEN"
_UNAUTHORIZED_BODY = b'{"error":"unauthorized"}'


def api_token_configured() -> bool:
    token = os.environ.get(WEB_TOKEN_ENV)
    return isinstance(token, str) and token != ""


def resolve_web_token(explicit: str | None = None) -> str | None:
    """解析生效 token：显式参数 > 环境变量；空串视为未配置。"""
    token = explicit if explicit is not None else os.environ.get(WEB_TOKEN_ENV)
    return token if token else None


def extract_bearer(authorization: str | None) -> str | None:
    """从 ``Authorization: Bearer <token>`` 头取 token；非 Bearer/空 → None。"""
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    value = value.strip()
    if scheme.lower() != "bearer" or not value:
        return None
    return value


def query_token(query_string: bytes | str) -> str | None:
    """从 URL 查询串取 ``token`` 参数（浏览器 WebSocket/下载链接载体）。"""
    raw = query_string.decode("latin-1") if isinstance(query_string, bytes) else query_string
    values = parse_qs(raw or "").get("token")
    return values[0] if values else None


def bearer_token_from_headers(headers: Any) -> str | None:
    if headers is None:
        return None
    raw = headers.get("authorization") if hasattr(headers, "get") else None
    if not isinstance(raw, str):
        return None
    return extract_bearer(raw)


def bearer_token_from_query(query_params: Any) -> str | None:
    if query_params is None:
        return None
    token = query_params.get("token") if hasattr(query_params, "get") else None
    return token if isinstance(token, str) and token else None


def provided_token(scope: dict) -> str | None:
    """从 ASGI scope 提取请求方 token：``?token=`` 优先，其次 Bearer 头。"""
    token = query_token(scope.get("query_string") or b"")
    if token:
        return token
    for name, value in scope.get("headers") or []:
        if name.decode("latin-1").lower() == "authorization":
            return extract_bearer(value.decode("latin-1"))
    return None


def token_matches(provided: str | None, expected: str) -> bool:
    """常数时间比较（防时序侧信道）。"""
    if provided is None:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def authorize_api_request(*, ctx: Any = None, client_host: str | None = None,
                          bearer: str | None = None) -> str | None:
    """校验 API 请求授权；未授权返回拒因文案（载体映射 401），通过则返回 None。"""
    del client_host
    owner_token = os.environ.get(WEB_TOKEN_ENV)
    if not isinstance(owner_token, str) or owner_token == "":
        return None
    if bearer is None or bearer == "":
        return "missing bearer token"
    if secrets.compare_digest(bearer, owner_token):
        return None
    registry = ctx.get("peers") if ctx is not None else None
    if registry is not None and registry.accepts_bearer(bearer):
        return None
    return "invalid bearer token"


def resolve_gateway_peer(ctx: Any, bearer: str | None):
    from ..peer_context import owner_peer

    registry = ctx.get("peers") if ctx is not None else None
    if registry is None:
        return owner_peer()
    if bearer is None or bearer == "":
        return owner_peer()
    owner_token = os.environ.get(WEB_TOKEN_ENV)
    if isinstance(owner_token, str) and owner_token and secrets.compare_digest(
            bearer, owner_token):
        return owner_peer("owner-bearer")
    return registry.resolve_bearer(bearer)


def _peer_accepts(ctx: Any, provided: str | None) -> bool:
    if ctx is None or not provided:
        return False
    registry = ctx.get("peers")
    return registry is not None and registry.accepts_bearer(provided)


class TokenGateMiddleware:
    """ASGI 中间件：配置 token 后，``/api/*`` 全域强制（静态 SPA 不设门）。

    http 失败 → 401 JSON；websocket 升级失败 → ``websocket.http.response.*``
    写 HTTP 401 后 close（上游 rejectRemoteStreamUpgrade 同形）。
    owner token 与已登记 peer access token 都放行。
    """

    def __init__(self, app: Any, token: str, ctx: Any = None) -> None:
        if not isinstance(token, str) or not token:
            raise ValueError("web token gate requires a non-empty token")
        self.app = app
        self.token = token
        self.ctx = ctx

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") not in ("http", "websocket") \
                or not (scope.get("path") or "").startswith("/api"):
            await self.app(scope, receive, send)
            return
        provided = provided_token(scope)
        if token_matches(provided, self.token) or _peer_accepts(self.ctx, provided):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "http":
            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [(b"content-type", b"application/json")],
            })
            await send({"type": "http.response.body", "body": _UNAUTHORIZED_BODY})
            return
        await send({
            "type": "websocket.http.response.start",
            "status": 401,
            "headers": [(b"content-type", b"application/json")],
        })
        await send({"type": "websocket.http.response.body", "body": _UNAUTHORIZED_BODY})
        await send({"type": "websocket.close", "code": 1008})
