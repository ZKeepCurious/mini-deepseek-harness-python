import { rpc, type RpcOptions } from "./rpc";

function typertRequest(body: Record<string, unknown>): { request: Record<string, unknown> } {
  return { request: body };
}

export interface PluginRuntimeRow {
  pluginId: string;
  packageId: string;
  kind: "installed" | "dynamic";
  status: string;
  ownerScope: string;
  visibility: string;
  residency: string;
  runId?: string;
}

export interface PluginRuntimeSurface {
  runId: string;
  generation: number;
  provides: { services: string[]; remotes: string[]; tools: string[] };
  invoke: { operations: Array<{ id: string; kind: string; serviceKey?: string }> };
}

export async function pluginRuntimeInventory(
  sessionId?: string,
  options?: RpcOptions,
): Promise<{ rows: PluginRuntimeRow[] }> {
  return rpc(
    "pluginRuntime/inventory",
    typertRequest(sessionId === undefined ? {} : { sessionId }),
    options,
  );
}

export async function pluginRuntimeActivate(
  sessionId: string,
  pluginId: string,
  options?: RpcOptions,
): Promise<{
  runId: string;
  generation: number;
  surface: PluginRuntimeSurface;
}> {
  return rpc("pluginRuntime/activate", typertRequest({ sessionId, pluginId }), options);
}

export async function pluginRuntimeInvoke(
  runId: string,
  generation: number,
  operationId: string,
  input?: Record<string, unknown>,
  options?: RpcOptions,
): Promise<{ ok: boolean; value?: unknown }> {
  return rpc(
    "pluginRuntime/invoke",
    typertRequest({
      runId,
      generation,
      operationId,
      ...(input === undefined ? {} : { input }),
    }),
    options,
  );
}

export async function pluginRuntimeDeactivate(
  runId: string,
  options?: RpcOptions,
): Promise<{ status: string; runId: string }> {
  return rpc("pluginRuntime/deactivate", typertRequest({ runId }), options);
}