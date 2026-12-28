"""有界 async 清理（对齐 upstream `McpGeneration.finish`）。"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

CLEANUP_UNSETTLED = "MCP cleanup did not settle"

__all__ = [
    "CLEANUP_UNSETTLED",
    "await_bounded",
    "finish_generation_close",
]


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
    """在 `closeTimeoutMs` 预算内执行有序清理，返回 `{closeConfirmed, cleanupError?}`。"""
    close_observed = False
    cleanup_error: str | None = None

    async def work() -> None:
        nonlocal close_observed, cleanup_error
        for step in steps:
            try:
                await step()
                close_observed = True
            except asyncio.CancelledError:
                raise
            except BaseException as error:  # noqa: BLE001
                cleanup_error = cleanup_error or (str(error) if str(error) else CLEANUP_UNSETTLED)

    try:
        await asyncio.wait_for(work(), timeout=timeout_s)
        result: dict[str, Any] = {"closeConfirmed": True}
        if cleanup_error is not None:
            result["cleanupError"] = cleanup_error
        return result
    except BaseException as error:  # noqa: BLE001
        message = cleanup_error or (str(error) if str(error) else CLEANUP_UNSETTLED)
        return {
            "closeConfirmed": (not transport_opened) or close_observed,
            "cleanupError": message,
        }