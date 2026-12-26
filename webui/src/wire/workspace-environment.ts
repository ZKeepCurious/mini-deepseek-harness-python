import { rpc } from "./rpc";
import type { EnvironmentView, WorkspaceRoster, WorkspaceView } from "./workspaces";

export interface WorkspaceResourceDir {
  kind: "dir";
  path: string;
}

export interface WorkspaceResourceUnavailable {
  path: string;
  reason: string;
}

export function environmentForWorkspace(
  roster: WorkspaceRoster,
  workspace: WorkspaceView,
): EnvironmentView | undefined {
  const environmentId = workspace.defaultEnvironmentId;
  if (environmentId === undefined) return undefined;
  return roster.environments?.find((item) => item.environmentId === environmentId);
}

export async function checkWorkspaceResources(
  resources: WorkspaceResourceDir[],
): Promise<WorkspaceResourceUnavailable[]> {
  const value = await rpc<{ unavailable: WorkspaceResourceUnavailable[] }>(
    "workspace/checkResources",
    { resources },
  );
  return value.unavailable ?? [];
}

export async function updateWorkspaceEnvironment(
  environmentId: string,
  resources: WorkspaceResourceDir[],
): Promise<EnvironmentView> {
  const value = await rpc<{ environment: EnvironmentView }>("workspace/updateEnvironment", {
    environmentId,
    resources,
  });
  return value.environment;
}