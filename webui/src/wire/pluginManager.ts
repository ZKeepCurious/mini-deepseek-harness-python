import { rpc } from "./rpc";

export interface PluginInfo {
  entryId: string;
  moduleName: string;
  enabled: boolean;
  fiberPhase?: string | null;
  patchId?: string;
  readOnlyReason?: string;
}

export interface BundleInfo {
  name: string;
  official: boolean;
  availability: string;
  enabled: boolean;
  installed: boolean;
  optional: boolean;
  removable: boolean;
  rows: Array<{ rowId: string; moduleName?: string; entryId: string }>;
  overrides: unknown[];
}

export interface InspectAccepted {
  status: "accepted";
  kind: string;
  name?: string;
  version?: string;
  description?: string;
  bundle: boolean;
  registry: string | null;
  module?: string;
  path?: string;
}

export interface InspectRefused {
  status: "refused";
  problem: string;
  reason: string;
}

export type InspectResult = InspectAccepted | InspectRefused;

export interface ChangeResult {
  changed: boolean;
  application: string;
  stage: string;
  target: string;
  enabled?: boolean;
  bundle?: string;
  version?: string;
  error?: { code: string; diagnostic?: string };
}

export async function listPlugins(): Promise<PluginInfo[]> {
  return rpc<PluginInfo[]>("pluginManager/listPlugins", {});
}

export async function setPluginEnabled(id: string, enabled: boolean): Promise<ChangeResult> {
  return rpc<ChangeResult>("pluginManager/setPluginEnabled", { id, enabled });
}

export async function inspectPlugin(spec: string): Promise<InspectResult> {
  return rpc<InspectResult>("pluginManager/inspect", { spec });
}

export async function installBundle(
  spec: string,
  options: {
    enabled?: boolean;
    requestId?: string;
    expected?: { name?: string; version?: string };
  } = {},
): Promise<ChangeResult> {
  return rpc<ChangeResult>("pluginManager/installBundle", { spec, ...options });
}

export async function cancelInstall(requestId: string): Promise<{ status: string }> {
  return rpc("pluginManager/cancelInstall", { requestId });
}

export async function waitForInstall(requestId: string): Promise<ChangeResult> {
  return rpc<ChangeResult>("pluginManager/waitForInstall", { requestId });
}

export async function listBundles(names?: string[]): Promise<BundleInfo[]> {
  return rpc<BundleInfo[]>("pluginManager/listBundles", names === undefined ? {} : { names });
}
