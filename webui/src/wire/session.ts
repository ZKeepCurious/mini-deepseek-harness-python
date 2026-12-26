import { rpc } from "./rpc";
import type { ModelSelection } from "./models";

export type { ModelCatalog, ModelCatalogGroup, ModelSelection } from "./models";
export { fetchModelCatalog, initializeDefaultModel } from "./models";

/** Install a session-scoped model choice (also persists deployment default when configured). */
export async function selectSessionModel(
  sessionId: string,
  provider: string,
  model: string,
  reasoningEffort?: string,
): Promise<{ selected: ModelSelection }> {
  return rpc("session/selectModel", {
    sessionId,
    provider,
    model,
    ...(reasoningEffort === undefined ? {} : { reasoningEffort }),
  });
}

