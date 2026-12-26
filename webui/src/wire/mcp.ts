import { rpc } from "./rpc";

export interface McpImportSecretView {
  path: Array<string | number>;
  set: boolean;
}

export interface McpImportEntry {
  name: string;
  source: string;
  disabled: boolean;
  transport?: { kind: string; command?: string; args?: string[]; url?: string };
  secrets?: McpImportSecretView[];
  unavailable?: string;
  conflict?: boolean;
}

export interface McpImportPreview {
  path: string;
  entries: McpImportEntry[];
}

export async function previewMcpImport(path: string): Promise<McpImportPreview> {
  return rpc<McpImportPreview>("mcpManager/previewImport", { path });
}
