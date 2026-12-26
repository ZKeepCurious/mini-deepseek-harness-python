export interface SessionStats {
  turns?: number;
  steps?: number;
  decodeTokensPerSecond?: number;
  model?: string;
  toolDurationMs?: number;
  timeToFirstTokenMs?: number;
}

export interface TokenUsage {
  inputTokens?: number;
  outputTokens?: number;
  totalTokens?: number;
  contextWindow?: number;
}

export interface StatsPills {
  activity: string | null;
  speed: string | null;
  tokens: string | null;
  context: string | null;
  timeToFirstToken: string | null;
}

function numberOf(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function sessionStatsOf(projections: Record<string, unknown> | undefined): SessionStats | null {
  const raw = projections?.sessionStats;
  if (typeof raw !== "object" || raw === null) return null;
  return raw as SessionStats;
}

export function tokenUsageOf(projections: Record<string, unknown> | undefined): TokenUsage | null {
  const raw = projections?.tokenUsage;
  if (typeof raw !== "object" || raw === null) return null;
  return raw as TokenUsage;
}

export function shouldShowActivity(stats: SessionStats | null): boolean {
  if (stats == null) return false;
  const steps = numberOf(stats.steps);
  return steps != null && steps > 0;
}

export function statsPills(
  projections: Record<string, unknown> | undefined,
  mode: "compact" | "detailed" = "detailed",
): StatsPills {
  const stats = sessionStatsOf(projections);
  const usage = tokenUsageOf(projections);
  const speed = stats == null ? null : numberOf(stats.decodeTokensPerSecond);
  const showActivity = shouldShowActivity(stats);
  const hideSpeed = mode === "compact" && speed == null;
  const input = usage == null ? null : numberOf(usage.inputTokens);
  const windowSize = usage == null ? null : numberOf(usage.contextWindow);
  const first = stats == null ? null : numberOf(stats.timeToFirstTokenMs);
  return {
    activity: showActivity
      ? `${stats?.turns ?? 0}t / ${stats?.steps ?? 0}s`
      : null,
    speed: hideSpeed || speed == null ? null : `${Math.round(speed)} tok/s`,
    tokens: usage == null
      ? null
      : `${numberOf(usage.inputTokens) ?? 0} → ${numberOf(usage.outputTokens) ?? 0}`,
    context: input != null && windowSize != null && windowSize > 0
      ? `${Math.round((input / windowSize) * 100)}%`
      : null,
    timeToFirstToken: first == null ? null : `${first} ms`,
  };
}

export function canResumeQueue(options: {
  running: boolean;
  draftEmpty: boolean;
  queueLength: number;
}): boolean {
  return !options.running && options.draftEmpty && options.queueLength > 0;
}
