// Passive session observe streams (session/observeEvent|observeState|observeProjections).
// Source: miniharness/web/api.py subscription classes + streams.py mux adapters.

import type { StreamHandle } from "./mux";

export type ObserveEventFrame =
  | { type: "ready" }
  | { type: "event"; event: Record<string, unknown> };

export type SessionPassiveState = {
  cursor: number;
  active: boolean;
  running: boolean;
  queue: unknown[] | null;
  pendingInput: unknown;
};

export type ObserveProjectionFrame =
  | { type: "ready" }
  | { type: "projection"; key: string; value: unknown; seq: number };

export function parseObserveEventFrame(value: unknown): ObserveEventFrame | null {
  if (typeof value !== "object" || value === null) return null;
  const record = value as Record<string, unknown>;
  if (record.type === "ready") return { type: "ready" };
  if (record.type === "event" && typeof record.event === "object" && record.event !== null) {
    return { type: "event", event: record.event as Record<string, unknown> };
  }
  return null;
}

export function parseObserveStateFrame(value: unknown): SessionPassiveState | null {
  if (typeof value !== "object" || value === null) return null;
  const record = value as Record<string, unknown>;
  if (typeof record.cursor !== "number") return null;
  return {
    cursor: record.cursor,
    active: Boolean(record.active),
    running: Boolean(record.running),
    queue: Array.isArray(record.queue) ? record.queue : record.queue === null ? null : null,
    pendingInput: record.pendingInput,
  };
}

/** Fold observeProjections frames for one session (ready is no-op). */
export function applyObserveProjectionFrame(
  current: Record<string, unknown>,
  frame: ObserveProjectionFrame,
): Record<string, unknown> {
  if (frame.type === "ready") return current;
  return { ...current, [frame.key]: frame.value };
}

export function parseObserveProjectionFrame(value: unknown): ObserveProjectionFrame | null {
  if (typeof value !== "object" || value === null) return null;
  const record = value as Record<string, unknown>;
  if (record.type === "ready") return { type: "ready" };
  if (
    record.type === "projection" &&
    typeof record.key === "string" &&
    typeof record.seq === "number"
  ) {
    return {
      type: "projection",
      key: record.key,
      value: record.value,
      seq: record.seq,
    };
  }
  return null;
}

/** Drain observeState until first state frame (or stream end). */
export async function readPassiveSessionState(
  openStream: (endpoint: string, payload: unknown) => StreamHandle,
  sessionId: string,
): Promise<SessionPassiveState | null> {
  const stream = openStream("session/observeState", { args: { sessionId } });
  try {
    for (;;) {
      const frame = await stream.next();
      if (frame.type === "item") {
        const state = parseObserveStateFrame(frame.value);
        if (state !== null) return state;
      } else if (frame.type === "end" || frame.type === "error") {
        return null;
      }
    }
  } finally {
    stream.close();
  }
}