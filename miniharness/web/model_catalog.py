"""部署级模型目录与默认模型初始化（对齐 settings-controller/models.ts）。"""

from __future__ import annotations

from typing import Any, Callable

__all__ = [
    "ModelCatalogFault",
    "build_model_catalog",
    "has_provider_api_key",
    "initialize_default_model",
    "list_configurable_providers",
    "list_llm_routes",
]


class ModelCatalogFault(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def list_llm_routes(adapter: Any) -> list[str]:
    profiles = getattr(adapter, "profiles", None)
    if isinstance(profiles, dict) and profiles:
        return list(profiles)
    provider = getattr(adapter, "provider", None)
    return [provider] if isinstance(provider, str) and provider else []


def list_configurable_providers(adapter: Any) -> list[dict]:
    declared = getattr(adapter, "configurable_providers", None)
    if declared is None:
        return []
    rows = declared() if callable(declared) else declared
    return [dict(row) for row in rows]


def _profile_at(namespaces: list[dict], ns: str, path: list[Any]) -> Any:
    entry = next((item for item in namespaces if item.get("ns") == ns), None)
    profile = entry.get("value") if entry is not None else None
    for key in path:
        if not isinstance(profile, dict):
            return None
        profile = profile.get(key)
    return profile


def has_provider_api_key(ctx: Any, adapter: Any) -> bool:
    settings = ctx.get("settings")
    credentials = ctx.get("credentials")
    if settings is None or credentials is None:
        raise ModelCatalogFault(
            "models/provider-credentials-unavailable",
            "provider credentials are unavailable",
            {},
        )
    described = settings.describe(redact_secrets=True)
    namespaces = described.get("namespaces") or []
    for provider in list_configurable_providers(adapter):
        provider_id = provider.get("provider")
        if provider_id == "deepseek-account":
            continue
        settings_ns = provider.get("settingsNs")
        if not isinstance(settings_ns, str) or settings_ns == "":
            continue
        settings_path = provider.get("settingsPath") or []
        if not isinstance(settings_path, list):
            continue
        profile = _profile_at(namespaces, settings_ns, settings_path)
        if not isinstance(profile, dict):
            continue
        ref = profile.get("apiKeyEnv")
        if not isinstance(ref, str) or ref == "":
            continue
        info = credentials.describe(ref)
        if info.get("configured"):
            return True
    return False


def build_model_catalog(
    *,
    ctx: Any,
    adapter: Any,
    default_selection: dict[str, Any],
    models_for_route: Callable[[str], list[dict[str, Any]]],
) -> dict[str, Any]:
    groups: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for route in list_llm_routes(adapter):
        display = route
        try:
            models = models_for_route(route)
            if models:
                groups.append({"id": route, "name": display, "models": models})
        except Exception as error:  # noqa: BLE001 - 按 provider 隔离失败
            failures.append({
                "id": route,
                "name": display,
                "message": error if isinstance(error, str) else str(error),
            })
    catalog: dict[str, Any] = {
        "default": dict(default_selection),
        "routableProviders": [group["id"] for group in groups],
        "groups": groups,
        "failures": failures,
    }
    auxiliary = ctx.get("auxiliaryModel")
    if auxiliary is not None:
        list_slots = getattr(auxiliary, "list", None)
        preview = getattr(auxiliary, "preview_automatic", None)
        if callable(list_slots):
            catalog["auxiliarySlots"] = list_slots()
        if callable(preview):
            by_provider = {group["id"]: group["models"] for group in groups}
            for failure in failures:
                by_provider.setdefault(failure["id"], None)
            catalog["auxiliaryAutomatic"] = preview(by_provider)
    return catalog


def initialize_default_model(
    *,
    ctx: Any,
    adapter: Any,
    default_selection: Callable[[], dict[str, Any]],
    catalog: Callable[[], dict[str, Any]],
    save_selection: Callable[[dict[str, Any]], None],
) -> None:
    provider = "deepseek-account"
    if has_provider_api_key(ctx, adapter):
        return
    built = catalog()
    if any(item.get("id") == provider for item in built.get("failures") or []):
        raise ModelCatalogFault(
            "models/provider-models-unavailable",
            f'provider "{provider}" catalog discovery failed',
            {"provider": provider},
        )
    group = next((item for item in built["groups"] if item["id"] == provider), None)
    models = group["models"] if group is not None else []
    if not models:
        raise ModelCatalogFault(
            "models/provider-models-unavailable",
            f'provider "{provider}" has no available models',
            {"provider": provider},
        )
    saved = default_selection()
    if (saved.get("provider") == provider
            and any(entry["id"] == saved.get("model") for entry in models)):
        return
    model = models[0]
    selection: dict[str, Any] = {"provider": provider, "model": model["id"]}
    default_effort = (model.get("reasoning") or {}).get("defaultEffort")
    if default_effort is not None:
        selection["reasoningEffort"] = default_effort
    save_selection(selection)