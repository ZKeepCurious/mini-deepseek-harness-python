import { rpc } from "./rpc";

export interface PluginMarketIndex {
  url: string;
  title?: unknown;
  fetchedAt?: number;
}

export interface PluginMarketInstall {
  kind?: string;
  spec?: string;
  module?: string;
  pip?: string;
  registry?: string;
}

export interface PluginMarketVersion {
  version: string;
  install?: PluginMarketInstall;
}

export interface PluginMarketEntry {
  name: string;
  title?: unknown;
  defaultVersion?: string;
  versions: PluginMarketVersion[];
  installation?: { status: string; installedVersion?: string };
}

export interface PluginMarketSearch {
  url: string;
  entries: PluginMarketEntry[];
  total: number;
  nextOffset: number | null;
  fetchedAt: number;
}

export async function listPluginIndexes(): Promise<PluginMarketIndex[]> {
  return rpc<PluginMarketIndex[]>("pluginMarket/listIndexes", {});
}

export async function setPluginIndexes(urls: string[]): Promise<void> {
  await rpc("pluginMarket/setIndexes", { urls });
}

export async function searchPluginMarket(
  url: string,
  query: { text?: string; offset?: number; limit?: number; refresh?: boolean } = {},
): Promise<PluginMarketSearch> {
  return rpc<PluginMarketSearch>("pluginMarket/search", {
    url,
    query: {
      sort: { kind: "index" },
      offset: query.offset ?? 0,
      limit: query.limit ?? 20,
      ...(query.text === undefined ? {} : { text: query.text }),
      ...(query.refresh === true ? { refresh: true } : {}),
    },
  });
}
