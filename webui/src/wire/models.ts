import { rpc } from "./rpc";
import type { ModelBadge } from "./modelBadge";

export interface ModelSelection {
  provider: string;
  model: string;
  reasoningEffort?: string;
}

export interface ModelReasoningEffort {
  id: string;
  name: string;
  description?: string;
}

export interface ModelReasoning {
  efforts: ModelReasoningEffort[];
  defaultEffort?: string;
}

export interface ModelCatalogGroup {
  id: string;
  name: string;
  models: Array<{
    id: string;
    name: string;
    description?: string;
    badge?: ModelBadge;
    reasoning?: ModelReasoning;
    inputModalities?: string[];
  }>;
}

export interface ModelCatalogFailure {
  id: string;
  name: string;
  message: string;
}

export interface AuxiliarySlot {
  id: string;
  settingsNs: string;
  label?: { en?: string; zh?: string; [locale: string]: string | undefined };
  defaultModel: string;
  defaultEffort: string;
  notice?: string;
}

export interface ModelCatalog {
  default: ModelSelection;
  routableProviders: string[];
  groups: ModelCatalogGroup[];
  failures: ModelCatalogFailure[];
  auxiliarySlots?: AuxiliarySlot[];
  auxiliaryAutomatic?: unknown;
}

/** Deployment model directory and current default selection (no Session required). */
export async function fetchModelCatalog(): Promise<ModelCatalog> {
  return rpc<ModelCatalog>("models/catalog", {});
}

/** Persist the default account model after a completed sign-in. */
export async function initializeDefaultModel(): Promise<void> {
  await rpc("models/initializeDefaultModel", {});
}