from __future__ import annotations

from typing import Any


class HealthBoard:
    def __init__(self) -> None:
        self._entries: dict[str, dict[str, Any]] = {}
        self._claimed: set[str] = set()

    def claim(self, name: str, initial: dict[str, Any] | None = None) -> dict[str, Any]:
        if name in self._claimed:
            raise RuntimeError(f"The health entry {name} is reported by another part")
        self._claimed.add(name)
        if initial is not None:
            self._entries[name] = initial
        held = True
        entry = self._entries

        def get() -> dict[str, Any] | None:
            return entry.get(name)

        def set_health(health: dict[str, Any]) -> None:
            if held:
                entry[name] = health

        def release() -> None:
            nonlocal held
            if not held:
                return
            held = False
            self._claimed.discard(name)
            entry.pop(name, None)

        return {"get": get, "set": set_health, "release": release}

    @property
    def all(self) -> dict[str, dict[str, Any]]:
        return dict(self._entries)