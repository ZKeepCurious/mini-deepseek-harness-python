// workspace/follow roster fold.
// Source: packages/api/workspace-controller feed.ts WorkspaceFollowIncrement.

export interface EnvironmentView {
  environmentId: string;
  resources: Array<{ kind: "dir"; path: string }>;
  createdAt: string;
  updatedAt: string;
}

export interface WorkspaceView {
  workspaceId: string;
  path: string;
  title: string;
  sessionIds: string[];
  defaultEnvironmentId?: string;
  createdAt?: string | number;
  updatedAt?: string | number;
}

export interface WorkspaceRoster {
  items: WorkspaceView[];
  environments?: EnvironmentView[];
  archivedSessionIds: string[];
  pinnedSessionIds: string[];
}

export const EMPTY_WORKSPACE_ROSTER: WorkspaceRoster = {
  items: [],
  archivedSessionIds: [],
  pinnedSessionIds: [],
};

/** 会话在工作区环境下的可列举目录根（project-folders / 多目录环境）。 */
export function workspaceDirectoryRootsForSession(
  roster: WorkspaceRoster,
  sessionId: string,
): string[] {
  for (const workspace of roster.items) {
    if (!workspace.sessionIds.includes(sessionId)) continue;
    const envId = workspace.defaultEnvironmentId;
    if (envId !== undefined) {
      const environment = roster.environments?.find((row) => row.environmentId === envId);
      const paths = (environment?.resources ?? [])
        .filter((row): row is { kind: "dir"; path: string } =>
          row.kind === "dir" && typeof row.path === "string" && row.path !== "")
        .map((row) => row.path);
      if (paths.length > 0) return paths;
    }
    if (workspace.path !== "") return [workspace.path];
  }
  return [];
}

export type WorkspaceFollowFrame =
  | { type: "baseline"; value: WorkspaceRoster }
  | { type: "upsert"; workspace: WorkspaceView }
  | { type: "remove"; workspaceId: string }
  | { type: "order"; workspaceIds: string[] }
  | { type: "archived"; archivedSessionIds: string[] }
  | { type: "pinned"; pinnedSessionIds: string[] }
  | { type: "environment"; environment: EnvironmentView }
  | { type: "environmentRemoved"; environmentId: string };

function asRecord(value: unknown): Record<string, unknown> | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string");
}

function workspaceViewOf(value: unknown): WorkspaceView | undefined {
  const record = asRecord(value);
  if (record === null || typeof record.workspaceId !== "string" || typeof record.path !== "string") {
    return undefined;
  }
  return {
    workspaceId: record.workspaceId,
    path: record.path,
    title: typeof record.title === "string" ? record.title : record.workspaceId,
    sessionIds: stringList(record.sessionIds),
    ...(typeof record.defaultEnvironmentId === "string"
      ? { defaultEnvironmentId: record.defaultEnvironmentId }
      : {}),
    ...(record.createdAt === undefined ? {} : { createdAt: record.createdAt as string | number }),
    ...(record.updatedAt === undefined ? {} : { updatedAt: record.updatedAt as string | number }),
  };
}

export function workspaceFollowFrameOf(value: unknown): WorkspaceFollowFrame | undefined {
  const record = asRecord(value);
  if (record === null || typeof record.type !== "string") return undefined;
  if (record.type === "baseline") {
    const nested = asRecord(record.value);
    if (nested === null) return undefined;
    const items: WorkspaceView[] = [];
    for (const item of Array.isArray(nested.items) ? nested.items : []) {
      const view = workspaceViewOf(item);
      if (view !== undefined) items.push(view);
    }
    const environments: EnvironmentView[] = [];
    for (const item of Array.isArray(nested.environments) ? nested.environments : []) {
      const env = asRecord(item);
      if (env === null || typeof env.environmentId !== "string") continue;
      environments.push({
        environmentId: env.environmentId,
        resources: Array.isArray(env.resources)
          ? (env.resources.filter(
              (r): r is { kind: "dir"; path: string } =>
                typeof r === "object" && r !== null && (r as { kind?: string }).kind === "dir"
                  && typeof (r as { path?: string }).path === "string",
            ))
          : [],
        createdAt: typeof env.createdAt === "string" ? env.createdAt : "",
        updatedAt: typeof env.updatedAt === "string" ? env.updatedAt : "",
      });
    }
    return {
      type: "baseline",
      value: {
        items,
        ...(environments.length > 0 ? { environments } : {}),
        archivedSessionIds: stringList(nested.archivedSessionIds),
        pinnedSessionIds: stringList(nested.pinnedSessionIds),
      },
    };
  }
  if (record.type === "upsert") {
    const workspace = workspaceViewOf(record.workspace);
    return workspace === undefined ? undefined : { type: "upsert", workspace };
  }
  if (record.type === "remove" && typeof record.workspaceId === "string") {
    return { type: "remove", workspaceId: record.workspaceId };
  }
  if (record.type === "order") {
    return { type: "order", workspaceIds: stringList(record.workspaceIds) };
  }
  if (record.type === "archived") {
    return { type: "archived", archivedSessionIds: stringList(record.archivedSessionIds) };
  }
  if (record.type === "pinned") {
    return { type: "pinned", pinnedSessionIds: stringList(record.pinnedSessionIds) };
  }
  if (record.type === "environment") {
    const nested = asRecord(record.environment);
    if (nested === null || typeof nested.environmentId !== "string") return undefined;
    return {
      type: "environment",
      environment: {
        environmentId: nested.environmentId,
        resources: Array.isArray(nested.resources)
          ? (nested.resources.filter(
              (r): r is { kind: "dir"; path: string } =>
                typeof r === "object" && r !== null && (r as { kind?: string }).kind === "dir"
                  && typeof (r as { path?: string }).path === "string",
            ))
          : [],
        createdAt: typeof nested.createdAt === "string" ? nested.createdAt : "",
        updatedAt: typeof nested.updatedAt === "string" ? nested.updatedAt : "",
      },
    };
  }
  if (record.type === "environmentRemoved" && typeof record.environmentId === "string") {
    return { type: "environmentRemoved", environmentId: record.environmentId };
  }
  return undefined;
}

export function applyWorkspaceFollowFrame(
  current: WorkspaceRoster,
  frame: WorkspaceFollowFrame,
): WorkspaceRoster {
  if (frame.type === "baseline") return frame.value;
  if (frame.type === "upsert") {
    const items = current.items.filter((item) => item.workspaceId !== frame.workspace.workspaceId);
    items.push(frame.workspace);
    return { ...current, items };
  }
  if (frame.type === "remove") {
    return { ...current, items: current.items.filter((item) => item.workspaceId !== frame.workspaceId) };
  }
  if (frame.type === "order") {
    const byId = new Map(current.items.map((item) => [item.workspaceId, item]));
    const items = frame.workspaceIds.flatMap((id) => {
      const item = byId.get(id);
      return item === undefined ? [] : [item];
    });
    for (const item of current.items) {
      if (!frame.workspaceIds.includes(item.workspaceId)) items.push(item);
    }
    return { ...current, items };
  }
  if (frame.type === "archived") return { ...current, archivedSessionIds: frame.archivedSessionIds };
  if (frame.type === "pinned") return { ...current, pinnedSessionIds: frame.pinnedSessionIds };
  if (frame.type === "environment") {
    const environments = [...(current.environments ?? [])];
    const index = environments.findIndex(
      (item) => item.environmentId === frame.environment.environmentId,
    );
    if (index >= 0) {
      environments[index] = frame.environment;
    } else {
      environments.push(frame.environment);
    }
    return { ...current, environments };
  }
  if (frame.type === "environmentRemoved") {
    return {
      ...current,
      environments: (current.environments ?? []).filter(
        (item) => item.environmentId !== frame.environmentId,
      ),
    };
  }
  return current;
}
