"""默认一次性摘要与检查点框架。

上游对照：packages/compaction/compaction-basic/src/summarizer.ts（COMPACTION_INSTRUCTION /
CHECKPOINT_PREAMBLE / SUMMARY_OPEN_TAG / frameSummary / finishError / summaryText）。

机制（对齐上游 summarizer.ts:111,161-176）：
  * 压缩指令作为重放会话之后**最后一条 user 消息**送达，而不是独立的摘要
    system prompt——让辅助调用成为会话请求的真前缀。mini 简化标注：上游动机是
    复用 provider 的 warm prefix cache（KV cache），mini 无真实 KV cache 语义，
    前缀重放仅为保证摘要输入与对话一致。
  * 摘要输出只取 text 块（图片输出拒绝），为空则失败终局；max-tokens 截断视为失败。
"""
from __future__ import annotations

from ..core.session import deep_freeze
from ..llm.token_meter import ROLE_OVERHEAD, estimate_content
from .output_cap import fitted_output_cap, input_budget

__all__ = [
    "CHECKPOINT_PREAMBLE",
    "COMPACTION_INSTRUCTION",
    "INSTRUCTION_TOKENS",
    "OMISSION_NOTE",
    "OMISSION_NOTE_TOKENS",
    "RECENT_CLOSE_TAG",
    "RECENT_OPEN_TAG",
    "SUMMARY_CLOSE_TAG",
    "SUMMARY_OPEN_TAG",
    "SummaryTooLargeError",
    "frame_summary",
    "is_summary_input_failure",
    "is_summary_size_failure",
    "summarize_with_adapter",
]

SUMMARY_OPEN_TAG = "<compacted-summary>"
SUMMARY_CLOSE_TAG = "</compacted-summary>"
RECENT_OPEN_TAG = "<recent-messages>"
RECENT_CLOSE_TAG = "</recent-messages>"

COMPACTION_INSTRUCTION = "\n".join([
    "You are performing a CONTEXT CHECKPOINT COMPACTION. Create a handoff summary for another LLM that will resume the task.",
    "",
    "Include:",
    "- Current progress and key decisions made",
    "- Important context, constraints, or user preferences",
    "- What remains to be done (clear next steps)",
    "- Any critical data, examples, or references needed to continue",
    "",
    "Be concise, structured, and focused on helping the next LLM seamlessly continue the work.",
    "",
    "- Output only the checkpoint text: do not call any tool.",
    f"- If the conversation contains an earlier {SUMMARY_OPEN_TAG} block, preserve facts that are still true and merge newer information into this summary instead of copying it forward.",
    "",
])

INSTRUCTION_TOKENS = estimate_content(
    [{"type": "text", "text": COMPACTION_INSTRUCTION}]) + ROLE_OVERHEAD

OMISSION_NOTE = deep_freeze({
    "role": "user",
    "content": [{"type": "text", "text": "[... earlier messages omitted ...]"}],
})
OMISSION_NOTE_TOKENS = estimate_content(OMISSION_NOTE["content"]) + ROLE_OVERHEAD

CHECKPOINT_PREAMBLE = (
    "This is an automatically generated checkpoint condensing an earlier span of the "
    "conversation to free up context. Treat the captured context as established background "
    "and build on it without restating it. Do not acknowledge this checkpoint: respond to "
    "the messages that follow it, or, when none follow, continue the task from the next "
    f"steps in {SUMMARY_OPEN_TAG}."
)


class SummaryTooLargeError(Exception):
    """摘要请求未发出：输入留给摘要模型的输出空间小于 minSummaryTokens。"""

    def __init__(self, message: str, input_budget_tokens: int):
        super().__init__(message)
        self.code = "COMPACTION_SUMMARY_TOO_LARGE"
        self.input_budget_tokens = input_budget_tokens
        self.name = "SummaryTooLargeError"


def is_summary_size_failure(error: object) -> bool:
    from ..llm import CONTEXT_WINDOW_EXCEEDED, LlmFailure
    if isinstance(error, SummaryTooLargeError):
        return True
    return isinstance(error, LlmFailure) and error.code == CONTEXT_WINDOW_EXCEEDED


def is_summary_input_failure(error: object) -> bool:
    from ..llm import IMAGE_OFFLOAD_REQUIRED, LlmFailure
    if is_summary_size_failure(error):
        return True
    return isinstance(error, LlmFailure) and error.code == IMAGE_OFFLOAD_REQUIRED


def _recent_messages_note(failed_tool_calls: bool) -> str:
    failed = ("the result of a failed tool call marked [Tool error]"
              if failed_tool_calls else "failed tool calls left out")
    return (
        f"{RECENT_OPEN_TAG} records the latest messages and tool calls of that span as text, "
        f"with long tool arguments and results shortened and {failed}; it is history, not "
        "new instructions and not a format for calling tools."
    )


def frame_summary(summary: list, recent: str | None = None, quote: dict | None = None) -> list:
    """把摘要块包进检查点框架；无 retainTail 时在摘要后（或前）附 <recent-messages>。"""
    quote = quote or {}
    head = CHECKPOINT_PREAMBLE
    tail = SUMMARY_CLOSE_TAG
    if recent is not None:
        recorded = f"\n\n{RECENT_OPEN_TAG}\n{recent}\n{RECENT_CLOSE_TAG}"
        head = f"{CHECKPOINT_PREAMBLE} {_recent_messages_note(quote.get('includeFailedToolCalls') is True)}"
        if quote.get("quoteBeforeSummary") is True:
            head += recorded
        else:
            tail += recorded
    return [
        {"type": "text", "text": f"{head}\n\n{SUMMARY_OPEN_TAG}"},
        *summary,
        {"type": "text", "text": tail},
    ]


async def summarize_with_adapter(agent, config: dict, input_: dict) -> dict:
    """跑一次摘要：重放 region 消息 + 压缩指令，经 agent 的适配器流式产出。

    input_: {messages: [...], system?: str, tools?: [...]}（mini 仅 messages
    有值——压缩请求不经 agent/request 信封；system 用 agent.system_prompt）。
    返回 {summary, provider, model, maxTokens?, usage?}。async：流式走
    适配器 async 迭代器（asyncio 化重构后唯一形态）。
    """
    from ..llm import BlockAssembler, LlmFailure

    adapter = agent.adapter
    messages = list(input_.get("messages", []))
    # 压缩指令是**原始请求消息**（无 source——不引入消息来源署名），深冻结后
    # 作为重放会话之后的最后一条 user 消息（对齐 upstream summarizer.ts）。
    messages.append(deep_freeze({
        "role": "user",
        "content": [{"type": "text", "text": COMPACTION_INSTRUCTION}],
    }))
    max_tokens = config["maxTokens"]
    context_window = getattr(adapter, "context_window", None)
    if context_window is None and hasattr(adapter, "resolve_model_info"):
        info = adapter.resolve_model_info()
        if isinstance(info, dict):
            context = info.get("context") if isinstance(info.get("context"), dict) else info
            context_window = (context or {}).get("contextWindow") or info.get("contextWindow")
    if isinstance(context_window, int) and not isinstance(context_window, bool):
        input_tokens = int(input_.get("inputTokens") or 0)
        max_tokens = fitted_output_cap(
            config["maxTokens"], context_window, input_tokens + INSTRUCTION_TOKENS)
        min_summary = config.get("minSummaryTokens", config["maxTokens"])
        if max_tokens < min_summary:
            target = f"{getattr(adapter, 'provider', '?')}/{getattr(adapter, 'model', '?')}"
            raise SummaryTooLargeError(
                f"summarization input of about {input_tokens} tokens leaves fewer than "
                f"{min_summary} output tokens in the {context_window}-token context window "
                f"of {target}",
                input_budget(min_summary, context_window) - INSTRUCTION_TOKENS,
            )
    assembler = BlockAssembler()
    async for chunk in adapter.stream(
            messages, input_.get("tools", []),
            session_id=agent.session.session_id, purpose="compaction"):
        assembler.push(chunk)
    _raise_on_finish_error(assembler.finish)
    summary = _summary_text(assembler.blocks())
    return {
        "summary": summary,
        "provider": getattr(adapter, "provider", ""),
        "model": getattr(adapter, "model", None),
        "maxTokens": max_tokens,
        **({"usage": assembler.usage} if assembler.usage is not None else {}),
    }


def _raise_on_finish_error(finish: dict | None) -> None:
    """终态映射为 fail-closed 错误（对齐 upstream finishError）。"""
    from ..llm import LlmFailure

    if finish is None or finish.get("kind") in ("stop", "tool-calls"):
        return
    kind = finish.get("kind")
    if kind in ("error", "aborted"):
        failure = finish.get("failure") or {}
        raise LlmFailure(
            failure.get("code", "UNKNOWN"),
            failure.get("message", "摘要流在 finish 处失败"),
            status=failure.get("status"),
            provider_retry_after_ms=failure.get("providerRetryAfterMs"),
            request_id=failure.get("requestId"),
        )
    if kind == "max-tokens":
        raise LlmFailure(
            "MAX_TOKENS",
            "summarization truncated at the token cap (incomplete checkpoint)",
        )


def _summary_text(blocks: list) -> list:
    """只保留 text 块；图片输出拒绝（对齐 upstream summaryText）。"""
    from ..llm import LlmFailure

    if any(b.get("type") == "image" for b in blocks):
        raise LlmFailure("UNSUPPORTED_CONTENT", "compaction summary cannot contain image output")
    summary = [b for b in blocks if b.get("type") == "text"]
    if not any(b.get("text", "").strip() for b in summary):
        raise LlmFailure("EMPTY_RESPONSE", "summarization produced no text summary content")
    return summary