"""压缩后端配置：加载期校验 + 按 provider/model 精确路由的策略合并 + 阈值/保留预算决议。

上游对照：packages/compaction/compaction-basic/src/config.ts（resolveConfig /
resolveModelPolicies / resolveTargetPolicy / resolveCompactSpec）。

配置键与默认值对齐：thresholdRatio 0.8 / headroomTokens 65536 / retainTail false /
retainRatio 0.16 / quoteRatio 0.16 / quoteTokens 32768 / maxTokens（缺省取
headroomTokens）/ minSummaryTokens min(16384, maxTokens) / maxSummaryOmissions 3 /
maxPressureFailures 3 / maxOverflowRetries 1 / auto True。出现 compactionRetries
即未知键报错。retainTokens 与 retainRatio 互斥。retainTail=false 时 spec 的
retainTokens 为 0，quoteTokens 按窗口比例截断。
"""
from __future__ import annotations

__all__ = [
    "DEFAULT_HEADROOM_TOKENS",
    "DEFAULT_MIN_SUMMARY_TOKENS",
    "DEFAULT_QUOTE_RATIO",
    "DEFAULT_QUOTE_TOKENS",
    "DEFAULT_RETAIN_RATIO",
    "DEFAULT_SUMMARY_TOOL_RESULT_LIMITS",
    "DEFAULT_THRESHOLD_RATIO",
    "PRUNE_MARKER_CHARS",
    "TargetPressureConfigError",
    "resolve_config",
    "resolve_quote_tokens",
    "resolve_spec",
    "resolve_target_policy",
]

DEFAULT_THRESHOLD_RATIO = 0.8
DEFAULT_RETAIN_RATIO = 0.16
DEFAULT_QUOTE_RATIO = 0.16
DEFAULT_QUOTE_TOKENS = 32_768
DEFAULT_HEADROOM_TOKENS = 65_536
DEFAULT_MIN_SUMMARY_TOKENS = 16_384
DEFAULT_SUMMARY_TOOL_RESULT_LIMITS = {
    "thresholdChars": 2048,
    "headChars": 1536,
    "tailChars": 448,
}
PRUNE_MARKER_CHARS = 39

POLICY_CONFIG_KEYS = frozenset({
    "thresholdRatio", "headroomTokens", "retainTail", "retainRatio", "retainTokens",
    "quoteRatio", "quoteTokens", "quoteBeforeSummary", "includeFailedToolCalls",
    "summarizationProvider", "summarizationModel", "maxTokens", "minSummaryTokens",
    "maxSummaryOmissions", "summaryToolResultLimits", "maxPressureFailures",
    "maxOverflowRetries",
})
BASIC_COMPACT_CONFIG_KEYS = POLICY_CONFIG_KEYS | frozenset({"modelPolicies", "auto"})
MODEL_POLICY_KEYS = POLICY_CONFIG_KEYS | frozenset({"provider", "model"})


class TargetPressureConfigError(Exception):
    """目标模型上下文容量配置失败（上游 config.ts TargetPressureConfigError）。"""

    def __init__(self, target_key: str, message: str):
        super().__init__(message)
        self.target_key = target_key


def resolve_config(config: dict | None = None) -> dict:
    """解析并校验默认策略（含可选 modelPolicies 覆盖表；detached 深拷贝）。"""
    config = dict(config or {})
    _validate_keys(config, BASIC_COMPACT_CONFIG_KEYS, "BasicCompactionConfig")
    _validate_policy(config, "BasicCompactionConfig")
    auto = config.get("auto", True)
    if not isinstance(auto, bool):
        raise ValueError("BasicCompactionConfig: auto must be a boolean")

    headroom_tokens = config.get("headroomTokens", DEFAULT_HEADROOM_TOKENS)
    max_tokens = config.get("maxTokens", headroom_tokens)
    _assert_positive_int(
        "BasicCompactionConfig.maxTokens (explicit or from headroomTokens)", max_tokens)
    threshold = config.get("thresholdRatio", DEFAULT_THRESHOLD_RATIO)
    retain_tail = config.get("retainTail", False)
    if not isinstance(retain_tail, bool):
        raise ValueError(
            f"BasicCompactionConfig.retainTail ({retain_tail}) must be a boolean")
    retention = _resolve_retention(config, DEFAULT_RETAIN_RATIO, None)
    if retain_tail:
        _validate_ratio_retention(threshold, retention[0], retention[1],
                                  "BasicCompactionConfig")
    summary_limits = _merge_tool_result_limits(
        DEFAULT_SUMMARY_TOOL_RESULT_LIMITS, config.get("summaryToolResultLimits"))
    _assert_tool_result_limits_fit("BasicCompactionConfig", summary_limits)
    max_tokens_explicit = "maxTokens" in config
    model_policies = _resolve_model_policies(
        config.get("modelPolicies"), threshold, retention[0], retention[1],
        headroom_tokens, max_tokens, max_tokens_explicit, retain_tail, summary_limits,
        config.get("minSummaryTokens"),
    )
    retain_ratio, retain_tokens = retention
    return {
        "thresholdRatio": threshold,
        "headroomTokens": headroom_tokens,
        "retainTail": retain_tail,
        "retainRatio": retain_ratio,
        "retainTokens": retain_tokens,
        "quoteRatio": config.get("quoteRatio", DEFAULT_QUOTE_RATIO),
        "quoteTokens": config.get("quoteTokens", DEFAULT_QUOTE_TOKENS),
        "quoteBeforeSummary": config.get("quoteBeforeSummary", False),
        "includeFailedToolCalls": config.get("includeFailedToolCalls", False),
        "summarizationProvider": config.get("summarizationProvider", ""),
        "summarizationModel": config.get("summarizationModel", ""),
        "maxTokens": max_tokens,
        "minSummaryTokens": _resolve_min_summary_tokens(
            "BasicCompactionConfig", config.get("minSummaryTokens"), max_tokens),
        "maxSummaryOmissions": config.get("maxSummaryOmissions", 3),
        "summaryToolResultLimits": summary_limits,
        "maxPressureFailures": config.get("maxPressureFailures", 3),
        "maxOverflowRetries": config.get("maxOverflowRetries", 1),
        "auto": auto,
        "modelPolicies": model_policies,
    }


def resolve_spec(policy: dict, context_window: int,
                 reserved_completion_tokens: int = 0) -> dict:
    """按模型上下文容量与保留的输出 token 换算具体预算（上游 resolveCompactSpec）。"""
    target = policy.get("target", "?")
    target_key = target if isinstance(target, str) else (
        f"{target.get('provider', '?')}/{target.get('model', '?')}"
        if isinstance(target, dict) else "?"
    )
    if not isinstance(context_window, int) or isinstance(context_window, bool) \
            or context_window <= 0:
        raise TargetPressureConfigError(
            target_key,
            f"BasicCompactionConfig: contextWindow ({context_window}) must be a positive integer",
        )
    if not isinstance(reserved_completion_tokens, int) \
            or isinstance(reserved_completion_tokens, bool) \
            or reserved_completion_tokens < 0:
        raise TargetPressureConfigError(
            target_key,
            f"BasicCompactionConfig: reservedCompletionTokens ({reserved_completion_tokens}) "
            "must be a non-negative integer",
        )
    message_budget = context_window - reserved_completion_tokens
    if message_budget <= 0:
        raise TargetPressureConfigError(
            target_key,
            f"compaction-basic: {target_key} reserves {reserved_completion_tokens} completion "
            f"tokens of its {context_window}-token context window, leaving no message budget; "
            "configure the adapter model's contextWindow above the effective request maxTokens",
        )
    pressure_budget = message_budget - policy["headroomTokens"]
    if pressure_budget <= 0:
        raise TargetPressureConfigError(
            target_key,
            f"compaction-basic: {target_key} reserves {reserved_completion_tokens} completion "
            f"tokens and {policy['headroomTokens']} headroom tokens of its {context_window}-token "
            "context window, leaving no pressure budget; reduce the effective request maxTokens "
            "or compaction headroomTokens, or configure a larger adapter model contextWindow",
        )
    threshold_tokens = int(min(context_window * policy["thresholdRatio"], pressure_budget))
    retain_tokens = 0
    if policy.get("retainTail"):
        retain_tokens = policy.get("retainTokens")
        if retain_tokens is None:
            retain_tokens = int(message_budget * policy["retainRatio"])
        if retain_tokens >= threshold_tokens:
            raise TargetPressureConfigError(
                target_key,
                f"BasicCompactionConfig: {target_key} retainTokens ({retain_tokens}) must be less "
                f"than threshold tokens {threshold_tokens}",
            )
    return {
        "contextWindow": context_window,
        "retainTail": bool(policy.get("retainTail")),
        "thresholdRatio": policy["thresholdRatio"],
        "thresholdTokens": threshold_tokens,
        "retainTokens": retain_tokens,
        "quoteTokens": resolve_quote_tokens(policy, context_window),
        "quoteBeforeSummary": bool(policy.get("quoteBeforeSummary")),
        "includeFailedToolCalls": bool(policy.get("includeFailedToolCalls")),
        "summarizationProvider": policy.get("summarizationProvider", ""),
        "summarizationModel": policy.get("summarizationModel", ""),
        "maxTokens": policy["maxTokens"],
        "minSummaryTokens": policy["minSummaryTokens"],
        "maxSummaryOmissions": policy["maxSummaryOmissions"],
        "summaryToolResultLimits": dict(policy["summaryToolResultLimits"]),
        "maxPressureFailures": policy["maxPressureFailures"],
        "maxOverflowRetries": policy["maxOverflowRetries"],
    }


def resolve_quote_tokens(policy: dict, context_window: int | None) -> int:
    """无 retainTail 时按窗口比例与绝对上限取较小值；retainTail 时引用为 0。"""
    if policy.get("retainTail"):
        return 0
    if context_window is None:
        return policy["quoteTokens"]
    return min(policy["quoteTokens"], int(context_window * policy["quoteRatio"]))


def resolve_target_policy(config: dict, target: dict) -> dict:
    """合并全局策略与 modelPolicies 精确覆盖（对齐 resolveTargetPolicy）。"""
    provider = target.get("provider", "")
    model = target.get("model", "")
    override = None
    for policy in config.get("modelPolicies", []):
        if policy["provider"] == provider and policy["model"] == model:
            override = policy
            break
    src = override if override is not None else {}
    inherit_retain_ratio = config["retainRatio"]
    inherit_retain_tokens = config.get("retainTokens")
    retain_ratio, retain_tokens = _resolve_retention(
        src, inherit_retain_ratio, inherit_retain_tokens,
    )
    result = {
        "target": f"{provider}/{model}",
        "thresholdRatio": src.get("thresholdRatio", config["thresholdRatio"]),
        "headroomTokens": src.get("headroomTokens", config["headroomTokens"]),
        "retainTail": src.get("retainTail", config["retainTail"]),
        "retainRatio": retain_ratio,
        "retainTokens": retain_tokens,
        "quoteRatio": src.get("quoteRatio", config["quoteRatio"]),
        "quoteTokens": src.get("quoteTokens", config["quoteTokens"]),
        "quoteBeforeSummary": src.get("quoteBeforeSummary", config["quoteBeforeSummary"]),
        "includeFailedToolCalls": src.get(
            "includeFailedToolCalls", config["includeFailedToolCalls"]),
        "summarizationProvider": src.get(
            "summarizationProvider", config["summarizationProvider"]),
        "summarizationModel": src.get(
            "summarizationModel", config["summarizationModel"]),
        "maxTokens": src.get("maxTokens", config["maxTokens"]),
        "minSummaryTokens": src.get("minSummaryTokens", config["minSummaryTokens"]),
        "maxSummaryOmissions": src.get(
            "maxSummaryOmissions", config["maxSummaryOmissions"]),
        "summaryToolResultLimits": _merge_tool_result_limits(
            config["summaryToolResultLimits"], src.get("summaryToolResultLimits")),
        "maxPressureFailures": src.get(
            "maxPressureFailures", config["maxPressureFailures"]),
        "maxOverflowRetries": src.get(
            "maxOverflowRetries", config["maxOverflowRetries"]),
    }
    return result


def _assert_ratio(name: str, value) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or value <= 0 or value > 1:
        raise ValueError(f"{name} ({value}) must be a number in (0, 1]")


def _assert_positive_int(name: str, value) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} ({value}) must be a positive integer")


def _assert_non_negative_int(name: str, value) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} ({value}) must be a non-negative integer")


def _assert_boolean(name: str, value) -> None:
    if not isinstance(value, bool):
        raise ValueError(f"{name} ({value}) must be a boolean")


def _validate_keys(config: dict, keys: frozenset, name: str) -> None:
    for key in config:
        if key not in keys:
            raise ValueError(f'{name}: unknown key "{key}"')


def _validate_summarization_pair(config: dict, name: str) -> None:
    provider = config.get("summarizationProvider")
    model = config.get("summarizationModel")
    if provider is not None and not isinstance(provider, str):
        raise ValueError(f"{name}.summarizationProvider must be a string")
    if model is not None and not isinstance(model, str):
        raise ValueError(f"{name}.summarizationModel must be a string")
    if provider is None and model is None:
        return
    if provider is None or model is None \
            or (len(provider) == 0) != (len(model) == 0):
        raise ValueError(
            f"{name}: summarizationProvider and summarizationModel must be set together "
            "as an empty or non-empty pair"
        )


def _validate_policy(config: dict, name: str) -> None:
    threshold_ratio = config.get("thresholdRatio")
    headroom_tokens = config.get("headroomTokens")
    retain_tail = config.get("retainTail")
    retain_ratio = config.get("retainRatio")
    retain_tokens = config.get("retainTokens")
    quote_ratio = config.get("quoteRatio")
    quote_tokens = config.get("quoteTokens")
    quote_before = config.get("quoteBeforeSummary")
    include_failed = config.get("includeFailedToolCalls")
    max_tokens = config.get("maxTokens")
    min_summary = config.get("minSummaryTokens")
    max_omissions = config.get("maxSummaryOmissions")
    limits = config.get("summaryToolResultLimits")
    max_pressure = config.get("maxPressureFailures")
    max_overflow = config.get("maxOverflowRetries")
    if threshold_ratio is not None:
        _assert_ratio(f"{name}.thresholdRatio", threshold_ratio)
    if headroom_tokens is not None:
        _assert_non_negative_int(f"{name}.headroomTokens", headroom_tokens)
    if retain_tail is not None:
        _assert_boolean(f"{name}.retainTail", retain_tail)
    if retain_ratio is not None:
        _assert_ratio(f"{name}.retainRatio", retain_ratio)
    if retain_tokens is not None:
        _assert_non_negative_int(f"{name}.retainTokens", retain_tokens)
    if retain_ratio is not None and retain_tokens is not None:
        raise ValueError(f"{name}: retainRatio and retainTokens are mutually exclusive")
    if quote_ratio is not None:
        _assert_ratio(f"{name}.quoteRatio", quote_ratio)
    if quote_tokens is not None:
        _assert_non_negative_int(f"{name}.quoteTokens", quote_tokens)
    if quote_before is not None:
        _assert_boolean(f"{name}.quoteBeforeSummary", quote_before)
    if include_failed is not None:
        _assert_boolean(f"{name}.includeFailedToolCalls", include_failed)
    if max_tokens is not None:
        _assert_positive_int(f"{name}.maxTokens", max_tokens)
    if min_summary is not None:
        _assert_positive_int(f"{name}.minSummaryTokens", min_summary)
    if max_omissions is not None:
        _assert_non_negative_int(f"{name}.maxSummaryOmissions", max_omissions)
    if limits is not None:
        if not isinstance(limits, dict):
            raise ValueError(f"{name}.summaryToolResultLimits must be an object")
        if limits.get("thresholdChars") is not None:
            _assert_positive_int(
                f"{name}.summaryToolResultLimits.thresholdChars", limits["thresholdChars"])
        if limits.get("headChars") is not None:
            _assert_non_negative_int(
                f"{name}.summaryToolResultLimits.headChars", limits["headChars"])
        if limits.get("tailChars") is not None:
            _assert_non_negative_int(
                f"{name}.summaryToolResultLimits.tailChars", limits["tailChars"])
    if max_pressure is not None:
        _assert_positive_int(f"{name}.maxPressureFailures", max_pressure)
    if max_overflow is not None:
        _assert_non_negative_int(f"{name}.maxOverflowRetries", max_overflow)
    _validate_summarization_pair(config, name)


def _resolve_retention(entry: dict, fallback_retain_ratio: float | None,
                       fallback_retain_tokens: int | None) -> tuple[float | None, int | None]:
    retain_ratio = entry.get("retainRatio")
    retain_tokens = entry.get("retainTokens")
    if retain_ratio is not None and retain_tokens is not None:
        raise ValueError(
            "BasicCompactionConfig: retainRatio and retainTokens are mutually exclusive"
        )
    if retain_ratio is not None:
        return retain_ratio, None
    if retain_tokens is not None:
        return None, retain_tokens
    return fallback_retain_ratio, fallback_retain_tokens


def _validate_ratio_retention(threshold_ratio: float, retain_ratio: float | None,
                              retain_tokens: int | None, name: str) -> None:
    if retain_ratio is not None and retain_ratio >= threshold_ratio:
        raise ValueError(
            f"{name}: retainRatio ({retain_ratio}) must be less than "
            f"the resolved thresholdRatio ({threshold_ratio})"
        )


def _resolve_min_summary_tokens(name: str, configured: int | None, max_tokens: int) -> int:
    if configured is None:
        return min(DEFAULT_MIN_SUMMARY_TOKENS, max_tokens)
    if configured > max_tokens:
        raise ValueError(
            f"{name}.minSummaryTokens ({configured}) must not exceed maxTokens ({max_tokens})"
        )
    return configured


def _merge_tool_result_limits(base: dict, override: dict | None) -> dict:
    if override is None:
        return dict(base)
    return {
        "thresholdChars": override.get("thresholdChars", base["thresholdChars"]),
        "headChars": override.get("headChars", base["headChars"]),
        "tailChars": override.get("tailChars", base["tailChars"]),
    }


def _assert_tool_result_limits_fit(name: str, limits: dict) -> None:
    kept = limits["headChars"] + PRUNE_MARKER_CHARS + limits["tailChars"]
    if kept > limits["thresholdChars"]:
        raise ValueError(
            f"{name}.summaryToolResultLimits: headChars + marker + tailChars ({kept}) "
            f"must be at most thresholdChars ({limits['thresholdChars']})"
        )


def _resolve_model_policies(configured: object,
                            global_threshold: float,
                            global_retain_ratio: float | None,
                            global_retain_tokens: int | None,
                            global_headroom: int,
                            global_max_tokens: int,
                            global_max_tokens_explicit: bool,
                            global_retain_tail: bool,
                            global_limits: dict,
                            global_min_summary: int | None) -> list[dict]:
    if configured is None:
        return []
    if not isinstance(configured, list):
        raise ValueError("BasicCompactionConfig: modelPolicies must be an array")
    seen: set[str] = set()
    result: list[dict] = []
    for index, source in enumerate(configured):
        name = f"BasicCompactionConfig: modelPolicies[{index}]"
        if not isinstance(source, dict):
            raise ValueError(f"{name} must be an object")
        _validate_keys(source, MODEL_POLICY_KEYS, name)
        provider = source.get("provider")
        model = source.get("model")
        if not isinstance(provider, str) or not provider:
            raise ValueError(f"{name}.provider must be a non-empty string")
        if not isinstance(model, str) or not model:
            raise ValueError(f"{name}.model must be a non-empty string")
        _validate_policy(source, name)
        key = f"{provider}\x00{model}"
        if key in seen:
            raise ValueError(
                f"BasicCompactionConfig: duplicate model policy for {provider}/{model}"
            )
        seen.add(key)
        entry_threshold = source.get("thresholdRatio", global_threshold)
        headroom = source.get("headroomTokens")
        retain_ratio, retain_tokens = _resolve_retention(
            source, global_retain_ratio, global_retain_tokens,
        )
        entry_max = source.get("maxTokens")
        if entry_max is None and not global_max_tokens_explicit and headroom is not None:
            entry_max = headroom
        resolved_max = entry_max if entry_max is not None else global_max_tokens
        _assert_positive_int(
            f"{name}.maxTokens (explicit or from headroomTokens)", resolved_max)
        retain_tail = source.get("retainTail", global_retain_tail)
        if retain_tail:
            _validate_ratio_retention(
                entry_threshold, retain_ratio, retain_tokens, name)
        min_summary = _resolve_min_summary_tokens(
            name, source.get("minSummaryTokens", global_min_summary), resolved_max)
        _assert_tool_result_limits_fit(
            name, _merge_tool_result_limits(global_limits, source.get("summaryToolResultLimits")))
        entry = {
            "provider": provider,
            "model": model,
            "thresholdRatio": entry_threshold,
        }
        if headroom is not None:
            entry["headroomTokens"] = headroom
        if retain_ratio is not None:
            entry["retainRatio"] = retain_ratio
        if retain_tokens is not None:
            entry["retainTokens"] = retain_tokens
        if "retainTail" in source:
            entry["retainTail"] = source["retainTail"]
        if entry_max is not None:
            entry["maxTokens"] = entry_max
        if source.get("maxOverflowRetries") is not None:
            entry["maxOverflowRetries"] = source["maxOverflowRetries"]
        if source.get("maxPressureFailures") is not None:
            entry["maxPressureFailures"] = source["maxPressureFailures"]
        if source.get("minSummaryTokens") is not None:
            entry["minSummaryTokens"] = min_summary
        for key_name in ("quoteRatio", "quoteTokens", "quoteBeforeSummary",
                         "includeFailedToolCalls", "summarizationProvider",
                         "summarizationModel", "maxSummaryOmissions",
                         "summaryToolResultLimits"):
            if source.get(key_name) is not None:
                entry[key_name] = source[key_name]
        result.append(entry)
    return result
