"""跨进程会话删除预留（对齐 session-persistence reserve_deletion）。"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

__all__ = [
    "SESSION_DELETE_UNSUPPORTED",
    "SessionAlreadyOwnedError",
    "SessionDeletionReservation",
]

SESSION_DELETE_UNSUPPORTED = "SESSION_DELETE_UNSUPPORTED"


class SessionAlreadyOwnedError(RuntimeError):
    """写锁或删除预留已被其他持有者占用。"""


class SessionDeletionReservation:
    """抢占删除写锁；`delete()` 移除制品，`release()` 释放锁。"""

    def __init__(self, lock: FileLock, session_dir: Path, persistence: Any,
                 session_id: str, cwd: str | None) -> None:
        self._lock = lock
        self._session_dir = session_dir
        self._persistence = persistence
        self._session_id = session_id
        self._cwd = cwd
        self._released = False

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._lock.release()

    def delete(self) -> None:
        if self._released:
            raise RuntimeError("deletion reservation already released")
        self._released = True
        self._lock.release()
        if self._session_dir.is_dir():
            shutil.rmtree(self._session_dir)

    def __enter__(self) -> SessionDeletionReservation:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


def try_acquire_session_lock(lock_path: Path, *, timeout: float = 0) -> FileLock:
    """非阻塞抢占会话级锁；失败抛 SessionAlreadyOwnedError。"""
    lock = FileLock(str(lock_path))
    try:
        lock.acquire(timeout=timeout)
    except Timeout as error:
        raise SessionAlreadyOwnedError(
            f"session writer lock is held: {lock_path}") from error
    return lock