import { useMemo } from "react";
import type { EventEnvelope } from "../wire";
import { groupRows } from "../trajectory/model";
import { MarkdownText } from "./MarkdownText";
import { ReasoningRow } from "./ReasoningRow";
import { ToolCallView } from "./tools/ToolCallView";
import { TurnNotice } from "./TurnNotice";
import { CommandCard } from "./CommandCard";
import { HistoryPager } from "./HistoryPager";
import { MessageFeedbackButtons } from "./MessageFeedbackButtons";
import type { MessageRating } from "../wire/feedback";
import { statsPills } from "../infra/stats";
import { ActionCardsPanel } from "./ActionCardsPanel";
import { SlotChain } from "../slots/SlotChain";
import type { ConversationEmptySlotContext } from "../slots/bootstrap";

interface Props {
  events: EventEnvelope[];
  running: boolean;
  blankSession?: boolean;
  historyHasMore?: boolean;
  onLoadEarlier?: () => void;
  feedbackEnabled?: boolean;
  feedbackRating?: (messageId: string) => MessageRating | undefined;
  onFeedbackRate?: (messageId: string, rating: MessageRating) => void;
  onFeedbackClear?: (messageId: string) => void;
  projections?: Record<string, unknown>;
  performanceUsage?: "compact" | "detailed";
  agentId?: string | null;
}

export function ChatView({
  events,
  running,
  blankSession = false,
  historyHasMore = false,
  onLoadEarlier,
  feedbackEnabled = false,
  feedbackRating,
  onFeedbackRate,
  onFeedbackClear,
  projections,
  performanceUsage = "detailed",
  agentId,
}: Props) {
  const rows = useMemo(() => groupRows(events), [events]);
  const pills = useMemo(
    () => statsPills(projections, performanceUsage),
    [projections, performanceUsage],
  );

  const emptyContext = useMemo(
    (): ConversationEmptySlotContext => ({ blankSession }),
    [blankSession],
  );

  if (events.length === 0) {
    return (
      <div className="chat-view">
        <SlotChain
          name="conversation.content.empty"
          context={emptyContext}
          fallback={
            <div className="empty">
              {blankSession ? "空白会话，可直接输入开始对话。" : "跟随会话中…（等待事件）"}
            </div>
          }
        />
      </div>
    );
  }

  return (
    <div className="chat-view">
      <div className="chat-scroll">
        {onLoadEarlier !== undefined && (
          <HistoryPager hasMore={historyHasMore} onLoad={onLoadEarlier} />
        )}
        {rows.map((row) => {
          if (row.kind === "turn") return null;
          if (row.kind === "summary") return null;
          if (row.kind === "notice") {
            return (
              <TurnNotice key={row.key} notice={row.notice} failure={row.failure} />
            );
          }
          if (row.kind === "webhook-notice") {
            return (
              <div className="chat-webhook-notice" key={row.key}>
                <button type="button" className="btn small ghost" disabled>
                  {row.summary}
                </button>
              </div>
            );
          }
          if (row.kind === "workflow-history") {
            return (
              <div className="chat-workflow-history dim" key={row.key}>
                {row.summary}
              </div>
            );
          }
          if (row.kind === "command") {
            return (
              <div className="chat-command" key={row.key}>
                <CommandCard row={row} />
              </div>
            );
          }
          if (row.kind === "tool") {
            return (
              <div className="chat-tool" key={row.key}>
                <ToolCallView row={row} terms={[]} />
              </div>
            );
          }
          return (
            <div className={`chat-message ${row.role === "user" ? "user" : "assistant"}`} key={row.key}>
              <div className="chat-who">
                {row.role === "user" ? "你" : row.role}
                {feedbackEnabled &&
                  row.role === "assistant" &&
                  row.messageId !== undefined &&
                  onFeedbackRate !== undefined &&
                  onFeedbackClear !== undefined && (
                    <MessageFeedbackButtons
                      messageId={row.messageId}
                      rating={feedbackRating?.(row.messageId)}
                      onRate={onFeedbackRate}
                      onClear={onFeedbackClear}
                    />
                  )}
              </div>
              <div className="chat-content">
                {row.blocks.map((block, index) =>
                  row.role === "assistant" ? (
                    block.type === "reasoning" ? (
                      <ReasoningRow key={index} text={block.text} />
                    ) : (
                      <MarkdownText key={index} text={block.text} variant="body" />
                    )
                  ) : (
                    <div key={index} className="chat-user-text">{block.text}</div>
                  ),
                )}
              </div>
            </div>
          );
        })}
        {agentId !== undefined && agentId !== null && agentId !== "" && (
          <ActionCardsPanel agentId={agentId} projection={projections?.actionCards} />
        )}
        {running && <div className="empty dim">agent 运行中…</div>}
        {(pills.activity || pills.speed || pills.tokens || pills.context || pills.timeToFirstToken) && (
          <div className="chat-stats" aria-label="session stats">
            {pills.activity !== null && <span className="badge">{pills.activity}</span>}
            {pills.speed !== null && <span className="badge">{pills.speed}</span>}
            {pills.tokens !== null && <span className="badge">{pills.tokens}</span>}
            {pills.context !== null && <span className="badge">{pills.context}</span>}
            {pills.timeToFirstToken !== null && <span className="badge">{pills.timeToFirstToken}</span>}
          </div>
        )}
      </div>
    </div>
  );
}
