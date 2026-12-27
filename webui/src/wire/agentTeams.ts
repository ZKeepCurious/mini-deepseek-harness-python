// `agentTeams` Remote（packages/team/agent-team @Remote setEnabled）.

import { rpc } from "./rpc";

export interface TeamTaskView {
  id: string;
  revision: number;
  subject: string;
  description: string;
  status: "pending" | "in_progress" | "completed" | "deleted";
  blockedBy: string[];
  writeScopes: string[];
  ready: boolean;
  writeScopeWarnings: string[];
  ownerId?: string;
  ownerName?: string;
}

export interface TeamProjection {
  enabled: boolean;
  tasks: TeamTaskView[];
  failure?: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const TASK_STATUSES = new Set(["pending", "in_progress", "completed", "deleted"]);

export function teamTaskViewOf(value: unknown): TeamTaskView | null {
  if (!isRecord(value)) return null;
  const status = value.status;
  if (typeof value.id !== "string" || typeof value.subject !== "string") return null;
  if (!TASK_STATUSES.has(String(status)) || status === "deleted") return null;
  return {
    id: value.id,
    revision: Number(value.revision),
    subject: value.subject,
    description: typeof value.description === "string" ? value.description : "",
    status: status as TeamTaskView["status"],
    blockedBy: Array.isArray(value.blockedBy) ? value.blockedBy.map(String) : [],
    writeScopes: Array.isArray(value.writeScopes) ? value.writeScopes.map(String) : [],
    ready: value.ready === true,
    writeScopeWarnings: Array.isArray(value.writeScopeWarnings)
      ? value.writeScopeWarnings.map(String)
      : [],
    ...(typeof value.ownerId === "string" ? { ownerId: value.ownerId } : {}),
    ...(typeof value.ownerName === "string" ? { ownerName: value.ownerName } : {}),
  };
}

export function agentTeamProjectionOf(value: unknown): TeamProjection | null {
  if (!isRecord(value)) return null;
  if (value.enabled !== true && value.enabled !== false) return null;
  const tasks: TeamTaskView[] = [];
  if (Array.isArray(value.tasks)) {
    for (const row of value.tasks) {
      const task = teamTaskViewOf(row);
      if (task !== null) tasks.push(task);
    }
  }
  return {
    enabled: value.enabled === true,
    tasks,
    ...(typeof value.failure === "string" ? { failure: value.failure } : {}),
  };
}

export async function setAgentTeamEnabled(
  agentId: string,
  enabled: boolean,
  options?: { signal?: AbortSignal },
): Promise<void> {
  await rpc("agentTeams/setEnabled", { agentId, enabled }, options);
}