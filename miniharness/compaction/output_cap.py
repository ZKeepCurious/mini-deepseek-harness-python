from __future__ import annotations

__all__ = ["MARGIN_ROOM_SHARE", "MARGIN_TOKENS", "fitted_output_cap", "input_budget"]

MARGIN_TOKENS = 32_768
MARGIN_ROOM_SHARE = 4


def fitted_output_cap(max_tokens: int, context_window: int, input_tokens: int) -> int:
    room = context_window - input_tokens
    return min(max_tokens, int(room - min(MARGIN_TOKENS, room / MARGIN_ROOM_SHARE)))


def input_budget(min_summary_tokens: int, context_window: int) -> int:
    if min_summary_tokens <= MARGIN_TOKENS * (MARGIN_ROOM_SHARE - 1):
        room = -(-min_summary_tokens * MARGIN_ROOM_SHARE // (MARGIN_ROOM_SHARE - 1))
    else:
        room = min_summary_tokens + MARGIN_TOKENS
    return context_window - room
