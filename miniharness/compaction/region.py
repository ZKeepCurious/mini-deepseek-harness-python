"""surface 保留区间选择 + 日志记录的压缩事务。

上游对照：packages/compaction/compaction-basic/src/region.ts（selectCompactableRange /
compactSurfaceRegion / validateSurfaceRegion / inspectCompactionEntryState）+
packages/compaction/compaction/src/tool-pairing.ts（配对平衡）。

事务顺序（对齐上游）：compaction/start 先落地为锁 → 摘要 → 校验区间仍稳定 →
compaction/summary → user/message 检查点（surfaceOp replace，sourceEventSeqs
覆盖 [startSeq, summarySeq, *shadowedSeqs]）→ compaction/end 释放锁；任何失败
路径恰好补一次 compaction/end（带 error），闭合失败留下可检测的孤儿锁。

mini 简化标注：同步模型下摘要期间无并发 surface 变更（工具不在 pre-step 执行），
稳定性校验保留但实际不会失败；崩溃孤儿锁与上游同语义——检出即 busy 拒绝
（上游 assertCompactionInactive 抛 ManualCompactionError('busy')，并无自动恢复；
仅 end-seed 之后的孤儿 start 视为上一会话生命周期的遗留而豁免）。
"""
from __future__ import annotations

import uuid
from typing import Any

from ..core.session import create_message, derive_event_message
from ..llm.token_meter import estimate_message
from .recent_messages import recent_messages
from .summarizer import frame_summary, summarize_with_adapter

__all__ = ["compact_surface_region", "inspect_compaction_entry_state", "select_compactable_range"]


def aborted(signal: Any) -> bool:
    """取消信号是否已触发（鸭子读取 `aborted`/`is_set()`，零跨层 import）。

    与 `shell.types.is_aborted` 同语义，但 compaction 属 L2、不得引 L3 的 shell。
    """
    if signal is None:
        return False
    value = getattr(signal, "aborted", None)
    if value is not None:
        return bool(value)
    is_set = getattr(signal, "is_set", None)
    return bool(is_set()) if callable(is_set) else False


def _recover_summary_error(agent, session, source_event_seqs, error, signal) -> bool:
    """提升 `compaction/summary-error` 恢复 waterfall；返回是否有监听者接手（可重试）。

    对齐上游 compaction-basic/src/region.ts 的 `dependencies.recover(...)`：
    `ctx.waterfall('compaction/summary-error', {session, sourceEventSeqs, error, signal}, () => false)`；
    监听者返回真值 = 表面修复成功、重试摘要。
    """
    ctx = getattr(agent, "ctx", None)
    if ctx is None:
        return False
    payload: dict = {
        "session": session,
        "sourceEventSeqs": list(source_event_seqs),
        "error": error,
    }
    if signal is not None:
        payload["signal"] = signal
    return bool(ctx.waterfall("compaction/summary-error", payload,
                              base=lambda _payload: False))


def _is_assistant_reply(session, event) -> bool:
    return event["type"] == "assistant/message" and derive_event_message(event) is not None


def _is_compact_checkpoint(event) -> bool:
    if event["type"] != "user/message":
        return False
    source = (event.get("data") or {}).get("source") or {}
    return source.get("kind") == "compact-checkpoint"


def _unread_step_index(session, surface_nodes: list) -> int | None:
    events = session.events
    assistant_idx = None
    result_idx = None
    for index in range(len(surface_nodes) - 1, -1, -1):
        event = events[surface_nodes[index]["seq"]]
        if assistant_idx is None and _is_assistant_reply(session, event):
            assistant_idx = index
        if result_idx is None and event["type"] == "tool/result":
            result_idx = index
        if assistant_idx is not None and result_idx is not None:
            break
    if assistant_idx is None or result_idx is None or result_idx < assistant_idx:
        return None
    balance = _balance(session)
    if not balance[result_idx + 1]:
        return None
    return assistant_idx


def select_compactable_range(session, measurement: dict, retain_tokens: int,
                             keep_unread: bool = True):
    """从头锚定的可压缩区间：保留定价的近期尾部，不切散工具调用/结果对。

    V3（上游 region.ts selectCompactableRange）：system 头节点**永不入区间**。
    keep_unread=True（压力路径）时，尚未被后续助手消息读过的工具结果留在检查点之后。
    返回 {start, end, tokens}，无安全区间返回 None。
    """
    priced = measurement["nodes"]
    if not priced:
        return None
    surface_nodes = session.surface_nodes()
    if len(surface_nodes) != len(priced) or any(
            n["seq"] != p["seq"] for n, p in zip(surface_nodes, priced)):
        raise ValueError("compaction: token-meter surface does not match the current session surface")

    first_idx = 0
    if surface_nodes and surface_nodes[0]["type"] == "system/message":
        first_idx = 1

    unread_idx = _unread_step_index(session, surface_nodes) if keep_unread else None
    unread_cap = unread_idx if unread_idx is not None else len(surface_nodes)
    keep_from = len(surface_nodes)
    retained = 0
    while keep_from > first_idx and (keep_from > unread_cap or retained < retain_tokens):
        keep_from -= 1
        retained += priced[keep_from]["tokens"]
    balance = _balance(session)
    while keep_from > first_idx:
        seq = surface_nodes[keep_from - 1]["seq"]
        event = session.events[seq]
        answered = (
            _is_assistant_reply(session, event)
            or event["type"] == "tool/result"
            or (keep_from == unread_idx and not _is_compact_checkpoint(event))
        )
        if answered and balance[keep_from]:
            break
        keep_from -= 1
    if keep_from <= first_idx:
        return None
    tokens = sum(node["tokens"] for node in priced[first_idx:keep_from])
    return {"start": surface_nodes[first_idx]["seq"],
            "end": surface_nodes[keep_from - 1]["seq"],
            "tokens": tokens}


def _quote_options(config: dict, spec: dict | None) -> dict:
    source = spec if spec is not None else config
    quote_tokens = source.get("quoteTokens", 0)
    if source.get("retainTail"):
        quote_tokens = 0
    return {
        "quoteTokens": quote_tokens,
        "quoteBeforeSummary": bool(source.get("quoteBeforeSummary")),
        "includeFailedToolCalls": bool(source.get("includeFailedToolCalls")),
        "summaryToolResultLimits": source.get("summaryToolResultLimits") or {
            "thresholdChars": 2048, "headChars": 1536, "tailChars": 448,
        },
        "checkpointLimitTokens": source.get("checkpointLimitTokens"),
    }


def _file_text(ref: dict) -> str:
    name = ref.get("name")
    return "[file]" if not name else f"[file: {name}]"


async def compact_surface_region(session, meter, agent, config: dict, start: int, end: int,
                                 signal: Any = None, spec: dict | None = None) -> dict:
    """在一个选定 surface 区间上跑完整压缩事务（start/end 为当前 surface 上的 seq）。

    返回压缩结果 {compactionId, startSeq, summarySeq, endSeq, summary,
    shadowedRange, shadowedSeqs, shadowedTokenCount}。async：摘要经适配器
    async 迭代器（asyncio 化重构后唯一形态）。

    摘要失败经 `compaction/summary-error` 恢复 waterfall（上游 compaction-basic/
    region.ts 的 recover 循环）：已取消 → 原错误抛出；无人恢复 → 原错误抛出；
    有人恢复（表面已被修复）→ 重选区间与输入后重试。
    """
    selection = _validate_surface_region(session, start, end)
    entry = inspect_compaction_entry_state(session.events)
    _assert_compaction_inactive(entry, "compaction")
    if entry["openTurn"] is None:
        raise RuntimeError("compactRegion: no open turn — automatic compaction events must be enclosed in a turn")
    owner = entry["openTurn"]

    compaction_id = str(uuid.uuid4())
    start_event = session.append("compaction/start", {
        "compactionId": compaction_id, "turn": owner,
    })
    failure = None
    closing = False
    try:
        measurement = meter.measure(session)
        selected = measurement["nodes"]
        current = session.surface_nodes()
        if len(selected) != len(current) or any(
                n["seq"] != c["seq"] for n, c in zip(selected, current)):
            raise ValueError("compaction: selected surface changed before summarization began")
        shadowed_tokens = sum(n["tokens"] for n in selected)
        quote = _quote_options(config, spec)
        input_ = _build_summarization_input(session, selection["shadowedSeqs"])
        while True:
            try:
                summary_result = await summarize_with_adapter(agent, config, input_)
                break
            except Exception as error:
                # 取消落在恢复窗口 → 不发恢复 waterfall，原错误上抛（上游
                # `if (signal?.aborted === true) throw error`）。
                if aborted(signal):
                    raise
                if not _recover_summary_error(agent, session, selection["shadowedSeqs"],
                                              error, signal):
                    raise
                # 表面可能已被恢复监听者修复：重选区间、重测预算、重建输入后重试。
                selection = _validate_surface_region(session, start, end)
                measurement = meter.measure(session)
                selected = measurement["nodes"]
                current = session.surface_nodes()
                if len(selected) != len(current) or any(
                        n["seq"] != c["seq"] for n, c in zip(selected, current)):
                    raise ValueError(
                        "compaction: selected surface changed before summarization began")
                shadowed_tokens = sum(n["tokens"] for n in selected)
                input_ = _build_summarization_input(session, selection["shadowedSeqs"])

        derived = []
        for seq in selection["shadowedSeqs"]:
            message = derive_event_message(session.events[seq])
            if message is not None:
                derived.append(message)

        def quote_text(budget: int) -> str | None:
            if budget <= 0:
                return None
            return recent_messages(
                derived, budget, estimate_message, _file_text,
                quote["summaryToolResultLimits"], quote["includeFailedToolCalls"],
            )

        def frame(recent: str | None):
            return create_message(
                "user",
                frame_summary(summary_result["summary"], recent, quote),
                {"kind": "compact-checkpoint", "compactionId": compaction_id},
            )

        recent = quote_text(quote["quoteTokens"])
        checkpoint = frame(recent)
        framed_tokens = meter.estimate_message(checkpoint)
        cap = quote.get("checkpointLimitTokens")
        limit_tokens = shadowed_tokens if cap is None else min(shadowed_tokens, cap)
        if recent is not None and framed_tokens >= limit_tokens:
            checkpoint = frame(None)
            framed_tokens = meter.estimate_message(checkpoint)
            shorter = quote_text(int((limit_tokens - framed_tokens) / 2))
            if shorter is not None:
                shortened = frame(shorter)
                shortened_tokens = meter.estimate_message(shortened)
                if shortened_tokens < limit_tokens:
                    checkpoint = shortened
                    framed_tokens = shortened_tokens
        if framed_tokens >= shadowed_tokens:
            raise ValueError(
                f"summary is not smaller than the shadowed content "
                f"({framed_tokens} estimated framed tokens >= {shadowed_tokens})"
            )
        closing = True
        summary_event = session.append("compaction/summary", {
            "compactionId": compaction_id,
            "summary": summary_result["summary"],
            "shadowedRange": {"start": start, "end": end},
            "shadowedSeqs": list(selection["shadowedSeqs"]),
            "shadowedTokenCount": shadowed_tokens,
            "provider": summary_result["provider"],
            "model": summary_result["model"],
            "maxTokens": summary_result["maxTokens"],
            **({"usage": summary_result["usage"]} if summary_result.get("usage") is not None else {}),
        })
        session.append("user/message", checkpoint, surfaceOp={
            "op": "replace", "startSeq": start, "endSeq": end,
        }, sourceEventSeqs=[start_event["seq"], summary_event["seq"], *selection["shadowedSeqs"]])
        end_event = session.append("compaction/end", {
            "compactionId": compaction_id, "turn": owner,
        })
    except Exception as error:
        failure = error
        if not closing:
            try:
                session.append("compaction/end", {
                    "compactionId": compaction_id, "turn": owner, "error": str(error),
                })
            except Exception as close_error:  # noqa: BLE001 - 闭合失败留下可检测孤儿锁
                raise close_error from error
    if failure is not None:
        raise failure
    return {
        "compactionId": compaction_id,
        "startSeq": start_event["seq"],
        "summarySeq": summary_event["seq"],
        "endSeq": end_event["seq"],
        "summary": summary_result["summary"],
        "shadowedRange": {"start": start, "end": end},
        "shadowedSeqs": list(selection["shadowedSeqs"]),
        "shadowedTokenCount": shadowed_tokens,
    }


def inspect_compaction_entry_state(events) -> dict:
    """倒扫日志：打开中的 turn、未闭合 compaction/start、最新 end-seed 边界。

    对齐上游 region.ts inspectCompactionEntryState 的独立判定。
    """
    open_turn = None
    open_turn_known = False
    unmatched_start = None
    compaction_known = False
    latest_end_seed = None
    for ev in reversed(events):
        etype = ev["type"]
        if latest_end_seed is None and etype == "session/end-seed":
            latest_end_seed = ev["seq"]
        if not compaction_known:
            if etype == "compaction/start":
                unmatched_start = ev
                compaction_known = True
            elif etype == "compaction/end":
                compaction_known = True
        if not open_turn_known:
            if etype == "turn/start":
                open_turn = ev["data"].get("turn")
                open_turn_known = True
            elif etype == "turn/end":
                open_turn_known = True
        if open_turn_known and compaction_known and latest_end_seed is not None:
            break
    return {"openTurn": open_turn, "unmatchedCompactionStart": unmatched_start,
            "latestEndSeedSeq": latest_end_seed}


# ---------- 内部 ----------

def _assert_compaction_inactive(entry: dict, stage: str) -> None:
    """拒绝未闭合的压缩锁；end-seed 之后的孤儿 start 属于更早会话生命周期。"""
    unmatched = entry["unmatchedCompactionStart"]
    if unmatched is None:
        return
    latest_seed = entry["latestEndSeedSeq"]
    if latest_seed is not None and latest_seed > unmatched["seq"]:
        return
    raise RuntimeError(
        f"{stage}: compaction already in progress; the session compaction lock is already active"
    )


def _validate_surface_region(session, start: int, end: int) -> dict:
    """校验一个 surface-position 区间（seq 命名），边界必须配对平衡。"""
    nodes = session.surface_nodes()
    balance = _balance(session)
    start_idx = next((i for i, n in enumerate(nodes) if n["seq"] == start), None)
    end_idx = next((i for i, n in enumerate(nodes) if n["seq"] == end), None)
    if start_idx is None:
        raise ValueError(f"compactRegion: start seq {start} not found in surface")
    if end_idx is None:
        raise ValueError(f"compactRegion: end seq {end} not found in surface")
    if start_idx > end_idx:
        raise ValueError(
            f"compactRegion: start seq {start} (position {start_idx}) is after end seq {end} (position {end_idx})"
        )
    if not balance[start_idx]:
        raise ValueError(f"compactRegion: start seq {start} is not a balanced boundary (would split a step's tool-call/result pair)")
    if not balance[end_idx + 1]:
        raise ValueError(f"compactRegion: end seq {end} is not a balanced boundary (would split a step, or the step is still open)")
    return {"start": start, "end": end, "startIdx": start_idx, "endIdx": end_idx,
            "shadowedSeqs": [n["seq"] for n in nodes[start_idx:end_idx + 1]]}


def _build_summarization_input(session, shadowed_seqs: list) -> dict:
    """重放被遮蔽区间的派生消息（上游 region.ts buildSummarizationInput，V3）：

    前缀 = **system 头派生消息**（surface node 0 的 system/message；无头或
    空投影则无前导 system 消息）+ 区域自身消息（surface 序）+ header 的
    tools（无 header 无 tools）。摘要调用是会话请求的真前缀（KV cache 复用
    动机，上游同款）。"""
    header = session.request_header()
    nodes = session.surface_nodes()
    system_message = None
    if nodes and nodes[0]["type"] == "system/message":
        system_message = derive_event_message(session.events[nodes[0]["seq"]])
    messages = []
    if system_message is not None:
        messages.append(system_message)
    for seq in shadowed_seqs:
        message = derive_event_message(session.events[seq])
        if message is not None:
            messages.append(message)
    tools = (header or {}).get("tools")
    input_tokens = sum(estimate_message(message) for message in messages)
    return {"messages": messages,
            "inputTokens": input_tokens,
            **({} if tools is None else {"tools": tools})}


# ---------- 工具配对平衡（tool-pairing.ts） ----------

def _balance(session) -> list:
    """surface 每条切割的配对平衡：N 个节点 → N+1 条切割（i 在节点 i 之前）。"""
    nodes = session.surface_nodes()
    events = session.events
    balance = [True]
    in_progress = 0
    for node in nodes:
        ev = events[node["seq"]]
        etype = ev["type"]
        if etype == "assistant/message":
            in_progress += sum(
                1 for b in ev["data"].get("message", {}).get("content", [])
                if b.get("type") == "tool-call"
            )
        elif etype == "tool/result":
            in_progress -= 1
            if in_progress < 0:
                raise ValueError(
                    f"tool-pairing balance: tool/result at surface seq {node['seq']} has no matching tool-call"
                )
        balance.append(in_progress == 0)
    return balance