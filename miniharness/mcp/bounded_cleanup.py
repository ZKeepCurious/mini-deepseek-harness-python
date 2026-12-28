"""有界 async 清理（对齐 upstream `McpGeneration.finish`）。"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

CLEANUP_UNSETTLED = "MCP cleanup did not settle"

__all__ = [
    "CLEANUP_UNSETTLED",
    "await_bounded",
    "finish_generation_close",
]


def _is_cancellation(error: BaseException) -> bool:
    if isinstance(error, asyncio.CancelledError):
        return True
    return error.__class__.__name__ == "CancelledError"


async def await_bounded(
    factory: Callable[[], Awaitable[Any]],
    *,
    timeout_s: float,
) -> tuple[bool, str | None]:
    """在限时内运行一步清理（与调用方同 task，满足 anyio CM 约束）。"""
    try:
        await asyncio.wait_for(factory(), timeout=timeout_s)
        return True, None
    except BaseException as error:  # noqa: BLE001 - 清理语义：记录而不冒泡
        message = str(error) if str(error) else CLEANUP_UNSETTLED
        return False, message


async def finish_generation_close(
    steps: list[Callable[[], Awaitable[Any]]],
    *,
    timeout_s: float,
    transport_opened: bool,
) -> dict[str, Any]:
    """在 `closeTimeoutMs` 预算内执行有序清理，返回 `{closeConfirmed, cleanupError?}`。

    MCP/anyio 要求 transport CM 的 exit 与 enter 在同一 task，且不能被 ``shield`` /
    ``create_task`` 包一层。逐步在同 task 内 ``await``；步骤若因 cancel scope 打出
    ``wait_for(step())`` 会取消进行中的 anyio ``__aexit__``，在 Py3.10–3.11 上留下
    cancel scope 并触发 ``different task`` / ``Event loop is closed``；仅限步前检查
    deadline，步内只做同 task 的裸 ``await``。
    """
    close_observed = False
    cleanup_error: str | None = None
    deadline = time.monotonic() + timeout_s
    budget_exhausted = False

    for step in steps:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            budget_exhausted = True
            cleanup_error = cleanup_error or CLEANUP_UNSETTLED
            break
        try:
            await step()
            close_observed = True
        except asyncio.TimeoutError:
            budget_exhausted = True
            cleanup_error = cleanup_error or CLEANUP_UNSETTLED
            break
        except BaseException as error:  # noqa: BLE001
            if _is_cancellation(error):
                cleanup_error = cleanup_error or (str(error) if str(error) else CLEANUP_UNSETTLED)
                break
            cleanup_error = cleanup_error or (str(error) if str(error) else CLEANUP_UNSETTLED)

    if close_observed:
        result: dict[str, Any] = {"closeConfirmed": True}
        if cleanup_error is not None:
            result["cleanupError"] = cleanup_error
        return result
    if not transport_opened:
        result = {"closeConfirmed": True}
        if cleanup_error is not None:
            result["cleanupError"] = cleanup_error
        return result
    if budget_exhausted:
        return {
            "closeConfirmed": False,
            "cleanupError": cleanup_error or CLEANUP_UNSETTLED,
        }
    if cleanup_error is not None:
        return {"closeConfirmed": True, "cleanupError": cleanup_error}
    return {
        "closeConfirmed": False,
        "cleanupError": cleanup_error or CLEANUP_UNSETTLED,
    }