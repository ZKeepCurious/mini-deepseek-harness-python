"""保留任务的乐观比较-更新（对齐 packages/schedule/schedule/src/update.ts）。

比较-更新契约：``expected`` 是调用方开始编辑时观察到的完整记录，deep-equal
当前记录才继续；否则返回 ``schedule_conflict``。省略的 change/title/prompt 保留
存储值；等价规范化时序保留 committed target；kind 可改变（以同一 ``now`` 重算）。
"""
from __future__ import annotations

from typing import Any

from .domain import (
    ScheduleInputError,
    ScheduleLogError,
    canonicalize_cron_expression,
    canonicalize_time_zone,
    create_after_schedule_record,
    create_at_schedule_record,
    create_cron_schedule_record,
    create_daily_schedule_record,
    create_every_schedule_record,
    create_weekly_schedule_record,
    decode_schedule_record,
    decode_stored_title,
    parse_at_input,
    parse_cron_input,
    parse_daily_input,
    parse_weekly_input,
    schedule_title,
    _epoch_from_canonical,
)

__all__ = [
    "create_schedule_record",
    "retained_title",
    "resolve_schedule_update",
    "update_schedule_record",
    "validate_timing",
]

_TIMING_SELECTORS = {
    "after": "after_seconds",
    "at": "at",
    "every": "every_seconds",
    "daily": "daily",
    "weekly": "weekly",
    "cron": "cron",
}


def validate_timing(value: Any) -> dict:
    """读取恰好一种 timing 选择器（对齐 update.ts validateTiming；无 rrule）。"""
    if not isinstance(value, dict):
        raise ScheduleInputError(
            "invalid_rule",
            "timing must contain exactly kind and its matching selector.")
    kind = value.get("kind")
    selector = _TIMING_SELECTORS.get(kind)
    if selector is None:
        raise ScheduleInputError(
            "invalid_rule",
            "timing must contain exactly kind and its matching selector.")
    keys = set(value)
    if keys != {"kind", selector}:
        raise ScheduleInputError(
            "invalid_rule",
            "timing must contain exactly kind and its matching selector.")
    return value


def create_schedule_record(id_: str, title: str, prompt: str, timing: Any,
                           now: int) -> dict:
    """从 timing 构造记录（对齐 createScheduleRecord）。"""
    value = validate_timing(timing)
    prompt = _schedule_prompt(prompt)
    title = schedule_title(title)
    kind = value["kind"]
    if kind == "after":
        return create_after_schedule_record(
            id_, prompt, value["after_seconds"], now, title)
    if kind == "at":
        return create_at_schedule_record(id_, prompt, value["at"], now, title)
    if kind == "every":
        return create_every_schedule_record(
            id_, prompt, value["every_seconds"], now, title)
    if kind == "daily":
        return create_daily_schedule_record(id_, prompt, value["daily"], now, title)
    if kind == "weekly":
        return create_weekly_schedule_record(
            id_, prompt, value["weekly"], now, title)
    if kind == "cron":
        return create_cron_schedule_record(id_, prompt, value["cron"], now, title)
    raise ScheduleInputError("invalid_rule", "unsupported timing kind")


def _timing_of(record: dict) -> dict:
    kind = record["kind"]
    if kind in ("after", "at"):
        return {"kind": "at", "at": record["scheduledAt"]}
    if kind == "every":
        return {"kind": "every", "every_seconds": record["everySeconds"]}
    if kind == "daily":
        return {
            "kind": "daily",
            "daily": {"time": record["time"], "time_zone": record["timeZone"]},
        }
    if kind == "weekly":
        return {
            "kind": "weekly",
            "weekly": {
                "time": record["time"],
                "time_zone": record["timeZone"],
                "weekdays": list(record["weekdays"]),
            },
        }
    if kind == "cron":
        return {
            "kind": "cron",
            "cron": {
                "expression": record["expression"],
                "time_zone": record["timeZone"],
            },
        }
    raise ScheduleInputError("invalid_rule", "unsupported record kind")


def update_schedule_record(current: dict, patch: dict, now: int,
                           resume: bool = False) -> dict:
    """应用 patch（对齐 updateScheduleRecord；无 rrule）。"""
    title = schedule_title(patch["title"] if patch.get("title") is not None
                           else current["title"])
    prompt = (current["prompt"] if patch.get("prompt") is None
              else _schedule_prompt(patch["prompt"]))
    timing = patch.get("timing")
    if timing is None:
        timing = _timing_of(current)
        changed = False
    else:
        timing = validate_timing(timing)
        changed = True
    if changed or resume:
        try:
            return create_schedule_record(current["id"], title, prompt, timing, now)
        except ScheduleInputError as error:
            if resume and not changed and error.code == "not_future":
                raise ScheduleInputError(
                    "not_future",
                    "This task has no future occurrence. Set a future schedule "
                    "before resuming it.") from error
            raise
    if title == current["title"] and prompt == current["prompt"]:
        return current
    return {**current, "title": title, "prompt": prompt}


def _validate_change(value: Any) -> dict:
    if not isinstance(value, dict):
        raise ScheduleInputError(
            "invalid_rule",
            "Timing change must be an object with exactly one supported timing selector.")
    selector = _TIMING_SELECTORS.get(value.get("kind"))
    keys = list(value.keys())
    if (selector is None or len(keys) != 2
            or "kind" not in keys or selector not in keys):
        raise ScheduleInputError(
            "invalid_rule",
            "Timing change must contain exactly kind and its matching timing selector.")
    return value


def _schedule_prompt(prompt: Any) -> str:
    if not isinstance(prompt, str) or prompt.strip() == "":
        raise ScheduleInputError(
            "invalid_prompt", "prompt must be non-empty after trimming.")
    return prompt.strip()


def retained_title(record: dict) -> str:
    """取出存储 title；缺失/空白/未 trim/超长抛 ScheduleLogError。"""
    return decode_stored_title(record["title"])


def _with_content(current: dict, title: str, prompt: str) -> dict:
    if title == current["title"] and prompt == current["prompt"]:
        return current
    return {**current, "title": title, "prompt": prompt}


def _changed_record(current: dict, title: str, prompt: str, value: Any,
                    now: int) -> dict:
    if value is None:
        return _with_content(current, title, prompt)
    change = _validate_change(value)
    kind = change["kind"]
    if kind == "at":
        if (current["kind"] in ("after", "at")
                and parse_at_input(change["at"]) == _epoch_from_canonical(current["scheduledAt"])):
            return _with_content(current, title, prompt)
        return create_at_schedule_record(current["id"], prompt, change["at"], now, title)
    if kind == "every":
        if (current["kind"] == "every"
                and change["every_seconds"] == current["everySeconds"]):
            return _with_content(current, title, prompt)
        return create_every_schedule_record(
            current["id"], prompt, change["every_seconds"], now, title)
    if kind == "daily":
        if current["kind"] == "daily":
            normalized = parse_daily_input(change["daily"])
            if (normalized["time"] == current["time"]
                    and normalized["timeZone"] == canonicalize_time_zone(current["timeZone"])):
                return _with_content(current, title, prompt)
        return create_daily_schedule_record(current["id"], prompt, change["daily"], now, title)
    if kind == "weekly":
        if current["kind"] == "weekly":
            normalized = parse_weekly_input(change["weekly"])
            if (normalized["time"] == current["time"]
                    and normalized["timeZone"] == canonicalize_time_zone(current["timeZone"])
                    and normalized["weekdays"] == list(current["weekdays"])):
                return _with_content(current, title, prompt)
        return create_weekly_schedule_record(current["id"], prompt, change["weekly"], now, title)
    if kind == "cron":
        if current["kind"] == "cron":
            normalized = parse_cron_input(change["cron"])
            if (normalized["expression"] == canonicalize_cron_expression(current["expression"])
                    and normalized["timeZone"] == canonicalize_time_zone(current["timeZone"])):
                return _with_content(current, title, prompt)
        return create_cron_schedule_record(current["id"], prompt, change["cron"], now, title)
    raise ScheduleInputError(
        "invalid_rule", "Timing change must contain exactly kind and its matching timing selector.")


def resolve_schedule_update(current: dict, expected: Any, change: Any, now: int,
                            content: Any = None) -> dict:
    """比较完整 observed 记录并解析一次名称/指令/时序更新（上游 resolveScheduleUpdate）。"""
    try:
        decoded = decode_schedule_record(expected)
    except ScheduleLogError:
        return {"code": "invalid_rule",
                "message": "expected must be a complete valid Schedule record."}
    if current != decoded:
        return {"id": current["id"], "updated": False, "code": "schedule_conflict"}
    try:
        retained = retained_title(current)
        content = content or {}
        title = retained if content.get("title") is None \
            else schedule_title(content["title"])
        prompt = current["prompt"] if content.get("prompt") is None \
            else _schedule_prompt(content["prompt"])
        record = _changed_record(current, title, prompt, change, now)
        return {"id": current["id"], "updated": record is not current, "record": record}
    except ScheduleInputError as error:
        return {"code": error.code, "message": error.message}
