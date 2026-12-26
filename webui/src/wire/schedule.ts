// schedule Host Remote（040）：list/edit/create + catalog。

import { rpc } from "./rpc";

export interface ScheduleTargetWire {
  kind: string;
  sessionId?: string;
  create?: Record<string, unknown>;
}

export interface ScheduleRecord {
  id: string;
  kind: string;
  title: string;
  prompt: string;
  scheduledAt: string;
  target?: ScheduleTargetWire;
}

export interface ScheduleCatalogEntry extends ScheduleRecord {
  sessionId: string;
  status: string;
  involvedSessionIds?: string[];
  updatedAt?: string;
  lastDelivery?: string;
}

export function scheduleRecordOf(x: unknown): ScheduleRecord | null {
  if (typeof x !== "object" || x === null) return null;
  const r = x as Record<string, unknown>;
  if (typeof r.id !== "string" || r.id === "") return null;
  if (typeof r.kind !== "string" || r.kind === "") return null;
  if (typeof r.title !== "string") return null;
  if (typeof r.prompt !== "string") return null;
  if (typeof r.scheduledAt !== "string" || r.scheduledAt === "") return null;
  const target =
    typeof r.target === "object" && r.target !== null
      ? (r.target as ScheduleTargetWire)
      : undefined;
  return {
    id: r.id,
    kind: r.kind,
    title: r.title,
    prompt: r.prompt,
    scheduledAt: r.scheduledAt,
    ...(target !== undefined ? { target } : {}),
  };
}

export type ScheduleTargetDraft =
  | { mode: "session"; sessionId: string }
  | { mode: "workspace"; workspaceId: string }
  | { mode: "directory"; cwd: string }
  | { mode: "default" };

export function scheduleTargetDraftFromWire(
  target: ScheduleTargetWire | undefined,
  fallbackSessionId: string,
): ScheduleTargetDraft {
  if (target === undefined) {
    return { mode: "session", sessionId: fallbackSessionId };
  }
  if (target.kind === "session" && typeof target.sessionId === "string") {
    return { mode: "session", sessionId: target.sessionId };
  }
  const create = target.create;
  if (create !== undefined) {
    const destination = create.destination;
    if (typeof destination === "object" && destination !== null) {
      const dest = destination as Record<string, unknown>;
      if (dest.kind === "workspace" && typeof dest.workspaceId === "string") {
        return { mode: "workspace", workspaceId: dest.workspaceId };
      }
      if (dest.kind === "directory" && typeof dest.cwd === "string") {
        return { mode: "directory", cwd: dest.cwd };
      }
      if (dest.kind === "default") return { mode: "default" };
    }
    if (typeof create.cwd === "string" && create.cwd !== "") {
      return { mode: "directory", cwd: create.cwd };
    }
  }
  return { mode: "default" };
}

export function scheduleTargetWireFromDraft(draft: ScheduleTargetDraft): ScheduleTargetWire {
  switch (draft.mode) {
    case "session":
      return { kind: "session", sessionId: draft.sessionId };
    case "workspace":
      return {
        kind: "new_once",
        create: { destination: { kind: "workspace", workspaceId: draft.workspaceId } },
      };
    case "directory":
      return {
        kind: "new_once",
        create: { destination: { kind: "directory", cwd: draft.cwd } },
      };
    default:
      return { kind: "new_once", create: { destination: { kind: "default" } } };
  }
}

export function scheduleTargetLabel(target: ScheduleTargetWire | undefined): string | null {
  if (target === undefined) return null;
  if (target.kind === "session" && typeof target.sessionId === "string") {
    return `投递：会话 ${target.sessionId}`;
  }
  if (target.kind === "new" || target.kind === "new_once") {
    const create = target.create;
    if (create === undefined) return "投递：新建会话";
    const destination = create.destination;
    if (typeof destination === "object" && destination !== null) {
      const dest = destination as Record<string, unknown>;
      if (dest.kind === "workspace" && typeof dest.workspaceId === "string") {
        return `投递：工作区 ${dest.workspaceId}`;
      }
      if (dest.kind === "directory" && typeof dest.cwd === "string") {
        return `投递：目录 ${dest.cwd}`;
      }
      if (dest.kind === "default") return "投递：默认目录";
    }
    if (typeof create.cwd === "string" && create.cwd !== "") {
      return `投递：目录 ${create.cwd}`;
    }
    return "投递：新建会话";
  }
  return `投递：${target.kind}`;
}

export function parseScheduleList(value: unknown): ScheduleRecord[] {
  if (!Array.isArray(value)) return [];
  const out: ScheduleRecord[] = [];
  for (const item of value) {
    const record = scheduleRecordOf(item);
    if (record !== null) out.push(record);
  }
  return sortSchedules(out);
}

export function sortSchedules<T extends ScheduleRecord>(records: T[]): T[] {
  return [...records].sort((a, b) => {
    const at = a.scheduledAt.localeCompare(b.scheduledAt);
    if (at !== 0) return at;
    return a.id.localeCompare(b.id);
  });
}

const KIND_LABELS: Record<string, string> = {
  after: "延迟一次",
  at: "定时一次",
  every: "固定间隔",
  daily: "每日",
  weekly: "每周",
  cron: "Cron",
};

export function scheduleKindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind;
}

export function formatScheduleInstant(iso: string, timeZone?: string): string {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return iso;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone,
  }).format(new Date(ms));
}

export function scheduleEditDeleteSucceeded(result: unknown): boolean {
  if (typeof result !== "object" || result === null) return false;
  const r = result as { deleted?: unknown };
  return r.deleted === true;
}

function filterSessionItems(sessionId: string, items: ScheduleCatalogEntry[]): ScheduleRecord[] {
  const scoped = items.filter(
    (row) =>
      row.sessionId === sessionId ||
      (row.involvedSessionIds !== undefined && row.involvedSessionIds.includes(sessionId)),
  );
  return sortSchedules(scoped);
}

export async function loadSessionSchedules(sessionId: string): Promise<ScheduleRecord[]> {
  const value = await rpc<{ items?: unknown }>("schedule/list", { active: true, limit: 500 });
  const items = parseScheduleCatalog(Array.isArray(value?.items) ? value.items : value);
  return filterSessionItems(sessionId, items);
}

export async function deleteSessionSchedule(
  sessionId: string,
  id: string,
  expectedUpdatedAt?: string,
): Promise<boolean> {
  void sessionId;
  const result = await rpc<unknown>("schedule/edit", {
    id,
    action: "delete",
    ...(expectedUpdatedAt !== undefined ? { expectedUpdatedAt } : {}),
  });
  return scheduleEditDeleteSucceeded(result);
}

export interface ScheduleDeliveryRecord {
  id: string;
  deliveredAt: string;
  messageId?: string;
}

export function parseScheduleHistory(value: unknown): ScheduleDeliveryRecord[] {
  if (typeof value !== "object" || value === null) return [];
  const record = value as Record<string, unknown>;
  if (record.code === "schedule_not_found") return [];
  const items = Array.isArray(record.items) ? record.items : Array.isArray(record.deliveries) ? record.deliveries : [];
  const out: ScheduleDeliveryRecord[] = [];
  for (const raw of items) {
    if (typeof raw !== "object" || raw === null) continue;
    const row = raw as Record<string, unknown>;
    const id = typeof row.id === "string" ? row.id : typeof row.deliveryId === "string" ? row.deliveryId : "";
    const deliveredAt =
      typeof row.deliveredAt === "string"
        ? row.deliveredAt
        : typeof row.at === "string"
          ? row.at
          : "";
    if (id === "" && deliveredAt === "") continue;
    out.push({
      id: id !== "" ? id : deliveredAt,
      deliveredAt,
      ...(typeof row.messageId === "string" ? { messageId: row.messageId } : {}),
    });
  }
  return out;
}

export async function loadScheduleHistory(
  _sessionId: string,
  scheduleId: string,
  limit = 20,
): Promise<ScheduleDeliveryRecord[]> {
  const value = await rpc<unknown>("schedule/history", { id: scheduleId, limit });
  return parseScheduleHistory(value);
}

export function scheduleCatalogEntryOf(x: unknown): ScheduleCatalogEntry | null {
  const record = scheduleRecordOf(x);
  if (record === null) return null;
  if (typeof x !== "object" || x === null) return null;
  const row = x as Record<string, unknown>;
  if (typeof row.sessionId !== "string" || row.sessionId === "") return null;
  if (typeof row.status !== "string" || row.status === "") return null;
  return {
    ...record,
    sessionId: row.sessionId,
    status: row.status,
    ...(typeof row.lastDelivery === "string" ? { lastDelivery: row.lastDelivery } : {}),
  };
}

export function parseScheduleCatalog(value: unknown): ScheduleCatalogEntry[] {
  if (!Array.isArray(value)) return [];
  const out: ScheduleCatalogEntry[] = [];
  for (const item of value) {
    const entry = scheduleCatalogEntryOf(item);
    if (entry !== null) out.push(entry);
  }
  return sortSchedules(out);
}

export async function loadScheduleCatalog(): Promise<ScheduleCatalogEntry[]> {
  const value = await rpc<unknown>("schedule/catalog", {});
  return parseScheduleCatalog(value);
}

export function scheduleEditUpdateSucceeded(result: unknown): boolean {
  if (typeof result !== "object" || result === null) return false;
  const row = result as { id?: unknown; code?: unknown };
  return typeof row.id === "string" && row.code === undefined;
}

export async function updateSessionSchedule(
  sessionId: string,
  id: string,
  expected: ScheduleRecord & { updatedAt?: string },
  patch: { title?: string; prompt?: string; target?: ScheduleTargetWire },
): Promise<boolean> {
  void sessionId;
  const result = await rpc<unknown>("schedule/edit", {
    id,
    action: "update",
    ...(expected.updatedAt !== undefined ? { expectedUpdatedAt: expected.updatedAt } : {}),
    patch: {
      ...(patch.title !== undefined ? { title: patch.title } : {}),
      ...(patch.prompt !== undefined ? { prompt: patch.prompt } : {}),
      ...(patch.target !== undefined ? { target: patch.target } : {}),
    },
  });
  return scheduleEditUpdateSucceeded(result);
}
