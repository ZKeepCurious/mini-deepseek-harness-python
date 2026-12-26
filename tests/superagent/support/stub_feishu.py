from __future__ import annotations

from typing import Any


class StubLarkCommands:
    def __init__(self) -> None:
        self.lark_responses: list[Any] = []
        self.lark_calls: list[list[str]] = []

    def enqueue(self, *responses: Any) -> None:
        self.lark_responses.extend(responses)

    async def lark(self, args: list[str]) -> Any:
        self.lark_calls.append(list(args))
        if not self.lark_responses:
            raise RuntimeError(f"unexpected lark call: {args}")
        return self.lark_responses.pop(0)