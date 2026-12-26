from __future__ import annotations

from typing import Any

__all__ = ["LlmRegistry", "install_llm"]


class LlmRegistry:
    """ctx.llm 多 provider 注册表（listProviders / listModels / resolveModelInfo）。"""

    def __init__(self):
        self._adapters: dict[str, Any] = {}

    def register(self, adapter) -> None:
        profiles = getattr(adapter, "profiles", None)
        if isinstance(profiles, dict) and profiles:
            for route in profiles:
                self._adapters[route] = adapter
            return
        provider = getattr(adapter, "provider", None)
        if isinstance(provider, str) and provider:
            self._adapters[provider] = adapter

    def list_providers(self) -> list[str]:
        return list(self._adapters)

    def list_configurable_providers(self) -> list[dict]:
        seen: list[dict] = []
        visited: set[int] = set()
        for adapter in self._adapters.values():
            marker = id(adapter)
            if marker in visited:
                continue
            visited.add(marker)
            declared = getattr(adapter, "configurable_providers", None)
            if declared is None:
                continue
            rows = declared() if callable(declared) else declared
            seen.extend(dict(row) for row in rows)
        return seen

    def list_models(self, provider: str) -> list:
        adapter = self._adapters.get(provider)
        if adapter is None:
            return []
        list_models = getattr(adapter, "list_models", None)
        if not callable(list_models):
            return []
        return list_models(provider)

    def resolve_model_info(self, provider: str, model: str | None = None) -> dict | None:
        adapter = self._adapters.get(provider)
        if adapter is None:
            return None
        resolve = getattr(adapter, "resolve_model_info", None)
        if not callable(resolve):
            return None
        return resolve(provider, model)

    def is_model_in_catalog(self, provider: str, model: str) -> bool:
        for item in self.list_models(provider):
            model_id = item.get("id") if isinstance(item, dict) else getattr(item, "id", None)
            if model_id == model:
                return True
        info = self.resolve_model_info(provider, model)
        return bool(info and info.get("model") == model)


def install_llm(ctx, adapter=None) -> LlmRegistry:
    existing = ctx.get("llm")
    if existing is not None:
        if adapter is not None and hasattr(existing, "register"):
            existing.register(adapter)
        return existing
    registry = LlmRegistry()
    if adapter is not None:
        registry.register(adapter)
    ctx.provide("llm", registry)
    return registry
