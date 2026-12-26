from __future__ import annotations

import inspect
from typing import Any, Callable

from superagent.infra.health import HealthBoard


class SourceRegistry:
    def __init__(
        self,
        settings: Callable[[], dict[str, Any]] | None = None,
        board: HealthBoard | None = None,
        registered: Callable[[dict[str, Any]], Callable[[], None]] | None = None,
    ) -> None:
        self._kinds: dict[str, dict[str, Any]] = {}
        self._health_entries: dict[str, dict[str, Any]] = {}
        self._settings = settings or (lambda: {"sources": {}, "policy": {"sources": {}}})
        self._board = board or HealthBoard()
        self._registered = registered or (lambda _kind: lambda: None)

    def register(self, kind: dict[str, Any]) -> Callable[[], None]:
        kind_id = kind["kind"]
        if kind_id in self._kinds:
            raise RuntimeError(f"Source kind already registered: {kind_id}")
        for name in kind.get("health") or []:
            if isinstance(name, str) and name.startswith("sync:"):
                raise RuntimeError(f"Source kind {kind_id} declares the health entry {name}, which another part reports")
        entries: dict[str, dict[str, Any]] = {}

        def release() -> None:
            for name, entry in entries.items():
                entry["release"]()
                self._health_entries.pop(name, None)

        try:
            for name in kind.get("health") or []:
                entries[name] = self._board.claim(name, {"state": "starting", "detail": ""})
                self._health_entries[name] = entries[name]
        except RuntimeError:
            release()
            raise
        self._kinds[kind_id] = kind
        unregistered = self._registered(kind)

        def unregister() -> None:
            self._kinds.pop(kind_id, None)
            release()
            unregistered()

        return unregister

    def health_entries(self, names: list[str] | tuple[str, ...]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for name in names:
            entry = self._health_entries.get(name)
            if entry:
                out[name] = entry
        return out

    def kind(self, kind_id: str) -> dict[str, Any] | None:
        return self._kinds.get(kind_id)

    def instances(self, settings: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        settings = settings or self._settings()
        sources = settings.get("sources") or {}
        installed = sorted(self._kinds.values(), key=lambda item: item["kind"])
        result = [
            {**self._resolve(item, sources.get(item["kind"])), "installed": True} for item in installed
        ]
        for sid, stored in sources.items():
            if sid not in self._kinds:
                result.append(
                    {
                        "id": sid,
                        "kind": sid,
                        "enabled": stored.get("enabled", False),
                        "config": stored.get("config") or {},
                        "installed": False,
                    }
                )
        return result

    def instance(self, kind_id: str, settings: dict[str, Any] | None = None) -> dict[str, Any] | None:
        settings = settings or self._settings()
        kind = self._kinds.get(kind_id)
        if not kind:
            return None
        sources = settings.get("sources") or {}
        return self._resolve(kind, sources.get(kind_id))

    def validate(self, kind_id: str, value: dict[str, Any]) -> dict[str, Any]:
        kind = self._kinds.get(kind_id)
        if not kind:
            raise RuntimeError(f"Source kind not installed: {kind_id}")
        schema = kind.get("schema")
        if not schema:
            return {"enabled": value.get("enabled", True), "config": value.get("config") or {}}
        config = schema(value.get("config") or {})
        return {"enabled": value.get("enabled", True), "config": config}

    def channel_allowed(self, channel: dict[str, Any], settings: dict[str, Any] | None = None) -> bool:
        settings = settings or self._settings()
        kind = self._kinds.get(channel.get("source", ""))
        if not kind:
            return False
        sources = settings.get("sources") or {}
        instance = self._resolve(kind, sources.get(kind["kind"]))
        if not instance.get("enabled"):
            return False
        allowed = (kind.get("channel") or {}).get("allowed")
        if allowed:
            return bool(allowed(channel.get("address") or {}, instance.get("config") or {}))
        return True

    def send(self, message: dict[str, Any], commands: Any = None) -> str:
        impl = getattr(self, "_send_impl", None)
        if impl:
            return impl(message, commands)
        channel = message.get("channel") or {}
        kind = self._kinds.get(channel.get("source", ""))
        if not kind:
            return "waiting"
        channel_impl = kind.get("channel")
        if not channel_impl:
            return "gone"
        result = channel_impl["send"]({"commands": commands}, message)
        if inspect.iscoroutine(result):
            import asyncio

            return asyncio.run(result)
        return result

    def link(self, channel: dict[str, Any], links: dict[str, Any]) -> dict[str, Any]:
        kind = self._kinds.get(channel.get("source", ""))
        link_fn = (kind.get("channel") or {}).get("link") if kind else None
        if link_fn:
            params = len(inspect.signature(link_fn).parameters)
            address = channel.get("address") or {}
            return link_fn(address, links) if params >= 2 else link_fn(address)
        source = channel.get("source", "")
        return {"url": "", "label": {"zh": source, "en": source}}

    def replies_to(self, trigger: dict[str, Any]) -> str | None:
        kind = self._kinds.get(trigger.get("source", ""))
        replies = kind.get("repliesTo") if kind else None
        return replies(trigger) if callable(replies) else None

    def thread_context(self, trigger: dict[str, Any], settings: dict[str, Any] | None = None) -> dict[str, Any] | None:
        settings = settings or self._settings()
        kind = self._kinds.get(trigger.get("source", ""))
        context = kind.get("threadContext") if kind else None
        if not kind or not context:
            return None
        sources = settings.get("sources") or {}
        instance = self._resolve(kind, sources.get(kind["kind"]))
        message_id = context["messageId"](trigger)
        config = instance.get("config") or {}

        async def read(commands: Any, part: str, cursor: str | None = None) -> dict[str, Any]:
            return await context["read"](commands, trigger, part, cursor, config)

        def images(text: str) -> list[Any]:
            images_fn = context.get("images")
            return images_fn(text) if images_fn else []

        return {"messageId": message_id, "read": read, "images": images}

    def scope(self, input: dict[str, Any], settings: dict[str, Any] | None = None) -> dict[str, Any]:
        settings = settings or self._settings()
        source = input.get("source", "")
        kind = self._kinds.get(source)
        stored = (settings.get("sources") or {}).get(source)
        if not kind:
            if stored:
                return {"listened": False, "reason": "source_not_installed"}
            return {"listened": True, "observed": False}
        instance = self._resolve(kind, stored)
        if not instance.get("enabled"):
            return {"listened": False, "reason": "source_disabled"}
        scope_fn = kind.get("scope")
        if scope_fn:
            if len(inspect.signature(scope_fn).parameters) >= 2:
                meta = input.get("meta") if isinstance(input.get("meta"), dict) else {}
                return scope_fn({"meta": meta}, instance.get("config") or {})
            return scope_fn(input)
        return {"listened": True, "observed": False}

    def _resolve(self, kind: dict[str, Any], stored: dict[str, Any] | None) -> dict[str, Any]:
        schema = kind.get("schema")
        config_in = (stored or {}).get("config") or {}
        enabled = (stored or {}).get("enabled", True)
        if schema:
            try:
                config = schema(config_in)
                ok = True
            except Exception:
                config = schema({})
                ok = False
            enabled = enabled and ok
        else:
            config = config_in
        return {"id": kind["kind"], "kind": kind["kind"], "enabled": enabled, "config": config}