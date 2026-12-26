from __future__ import annotations

from typing import Any, Callable

SLOT_PREFIX = "auxiliary-model-"
DEFAULT_CANDIDATES = (
    {"provider": "deepseek-account", "model": "deepseek-flash"},
    {"provider": "deepseek-official", "model": "deepseek-flash"},
)

DEFAULT_SLOTS = (
    {
        "id": "session-title",
        "defaultModel": "auxiliary",
        "defaultEffort": "lowest",
        "notice": "sessionLog",
        "label": {"en": "Session titles", "zh": "会话标题"},
    },
    {
        "id": "translation",
        "defaultModel": "auxiliary",
        "defaultEffort": "lowest",
        "label": {"en": "Translation", "zh": "翻译"},
    },
    {
        "id": "timeline-report",
        "defaultModel": "auxiliary",
        "defaultEffort": "inherit",
        "notice": "history",
        "label": {"en": "Timeline report", "zh": "时间线报告"},
    },
    {
        "id": "auto-review",
        "defaultModel": "primary",
        "defaultEffort": "inherit",
        "notice": "fullAccess",
        "label": {"en": "Auto review", "zh": "自动审查"},
    },
)

__all__ = [
    "AuxiliaryModel",
    "AuxiliaryModelError",
    "DEFAULT_CANDIDATES",
    "DEFAULT_SLOTS",
    "SLOT_PREFIX",
    "install_auxiliary_model",
]


class AuxiliaryModelError(Exception):
    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code
        self.name = "AuxiliaryModelError"


def _descriptor(task: dict) -> dict:
    row = {
        "id": task["id"],
        "settingsNs": SLOT_PREFIX + task["id"],
        "label": dict(task.get("label") or {}),
        "defaultModel": task["defaultModel"],
        "defaultEffort": task["defaultEffort"],
    }
    if task.get("notice") is not None:
        row["notice"] = task["notice"]
    if task.get("rowId") is not None:
        row["rowId"] = task["rowId"]
    return row


class AuxiliaryModel:
    """ctx.auxiliaryModel：辅助任务独立选路（上游 llm/auxiliary-model）。"""

    def __init__(self, ctx, config: dict | None = None):
        config = dict(config or {})
        model = config.get("model", "automatic")
        candidates = config.get("candidates")
        if candidates is None:
            candidates = list(DEFAULT_CANDIDATES)
        self.ctx = ctx
        self.config = {
            "model": model,
            "reasoningEffort": config.get("reasoningEffort"),
            "candidates": [dict(item) for item in candidates],
        }
        self._preferences: dict[str, Callable[[], dict]] = {}
        self._tasks: dict[str, list[dict]] = {}

    def list(self) -> list[dict]:
        return [owners[0] for owners in self._tasks.values() if owners]

    def preview_automatic(self, catalog: dict) -> dict | str | None:
        for candidate in self.config["candidates"]:
            listing = catalog.get(candidate["provider"], _MISSING)
            if listing is None:
                return None
            if listing is _MISSING:
                continue
            models = listing if isinstance(listing, list) else []
            if any(
                (item.get("id") if isinstance(item, dict) else getattr(item, "id", None))
                == candidate["model"]
                for item in models
            ):
                return {"provider": candidate["provider"], "model": candidate["model"]}
        return "primary"

    def register(self, task: dict) -> Callable[[], None]:
        descriptor = _descriptor(task)
        owners = self._tasks.setdefault(descriptor["id"], [])
        first = owners[0] if owners else None
        if first is not None:
            comparable = {**first, "rowId": None}
            incoming = {**descriptor, "rowId": None}
            if comparable != incoming:
                raise AuxiliaryModelError(
                    f'Conflicting declarations for auxiliary task "{descriptor["id"]}"',
                    "AUXILIARY_TASK_CONFLICT",
                )
        owners.append(descriptor)
        return lambda: self._unregister(descriptor)

    def _unregister(self, task: dict) -> None:
        owners = self._tasks.get(task["id"])
        if not owners:
            return
        try:
            owners.remove(task)
        except ValueError:
            return
        if not owners:
            self._tasks.pop(task["id"], None)

    def register_preference(self, task: str, read: Callable[[], dict]) -> Callable[[], None]:
        if task in self._preferences:
            raise AuxiliaryModelError(
                f'Duplicate preferences for "{task}"', "AUXILIARY_TASK_CONFLICT")
        self._preferences[task] = read
        return lambda: self._preferences.pop(task, None)

    def select(self, task: dict, primary: dict | None = None) -> dict:
        override = self._preferences.get(task["id"])
        preference = override() if override is not None else {}
        source = preference.get("model", task["defaultModel"])
        selection = self.config["model"] if source == "auxiliary" else source
        inherit = (
            source == "auxiliary"
            and task["defaultEffort"] == "inherit"
            and preference.get("reasoningEffort") is None
        )
        effort = self.config["reasoningEffort"] if inherit else preference.get("reasoningEffort")
        if isinstance(selection, dict):
            route = selection
        elif selection == "automatic":
            route = None
            llm = self.ctx.get("llm")
            for candidate in self.config["candidates"]:
                listed = False
                if llm is not None and hasattr(llm, "is_model_in_catalog"):
                    listed = bool(llm.is_model_in_catalog(
                        candidate["provider"], candidate["model"]))
                if listed:
                    route = candidate
                    break
            if route is None:
                route = primary
        elif source == "primary":
            route = primary
        else:
            route = primary
        if not route or not route.get("provider") or not route.get("model"):
            raise AuxiliaryModelError(
                "Select a primary model or set an auxiliary model.",
                "AUXILIARY_MODEL_UNAVAILABLE",
            )
        result = {"route": {"provider": route["provider"], "model": route["model"]}}
        if effort is not None:
            result["requestedEffort"] = effort
        return result

    @staticmethod
    def bind_slot(ctx, task: dict) -> dict:
        service = ctx.get("auxiliaryModel")
        descriptor = _descriptor(task)
        if service is not None:
            service.register(descriptor)

        async def resolve(primary=None):
            live = ctx.get("auxiliaryModel")
            if live is None:
                route = primary() if callable(primary) else primary
                if not route:
                    raise AuxiliaryModelError(
                        "Select a primary model or set an auxiliary model.",
                        "AUXILIARY_MODEL_UNAVAILABLE",
                    )
                return {"route": {"provider": route["provider"], "model": route["model"]}}
            return live.select(descriptor, primary() if callable(primary) else primary)

        return {"resolve": resolve, "id": descriptor["id"]}


_MISSING = object()


def install_auxiliary_model(ctx, config: dict | None = None) -> AuxiliaryModel:
    existing = ctx.get("auxiliaryModel")
    if existing is not None:
        return existing
    service = AuxiliaryModel(ctx, config)
    ctx.provide("auxiliaryModel", service)
    for slot in DEFAULT_SLOTS:
        service.register(slot)
    return service
