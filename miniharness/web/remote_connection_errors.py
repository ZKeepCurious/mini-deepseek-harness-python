"""remoteConnection Remote 错误（对齐 dsh-typert-protocol RemoteErrorDetailsMap）。"""
from __future__ import annotations

__all__ = ["RemoteConnectionError"]


class RemoteConnectionError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}