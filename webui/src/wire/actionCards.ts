import { rpc } from "./rpc";

export interface ActionCardProposal {
  cardId: string;
  turn?: number;
  action: string;
  title: string;
  brief: string;
  details?: Record<string, unknown>;
}

export interface ActionCardDecision {
  cardId: string;
  action: string;
  phase: string;
  data?: Record<string, unknown>;
}

export interface ActionCardsView {
  proposals: Record<string, ActionCardProposal>;
  decisions: Record<string, ActionCardDecision>;
}

export interface ActionCardActResult {
  status: "accepted" | "settled" | "refused" | "unconfirmed";
  reason?: string;
  decision?: ActionCardDecision;
}

export function actionCardsViewOf(value: unknown): ActionCardsView {
  if (typeof value !== "object" || value === null) {
    return { proposals: {}, decisions: {} };
  }
  const row = value as Record<string, unknown>;
  const proposals = row.proposals;
  const decisions = row.decisions;
  return {
    proposals:
      typeof proposals === "object" && proposals !== null
        ? (proposals as Record<string, ActionCardProposal>)
        : {},
    decisions:
      typeof decisions === "object" && decisions !== null
        ? (decisions as Record<string, ActionCardDecision>)
        : {},
  };
}

export async function actOnActionCard(
  agentId: string,
  cardId: string,
  verb: string,
  payload?: Record<string, unknown>,
): Promise<ActionCardActResult> {
  return rpc<ActionCardActResult>("actionCards/act", {
    agentId,
    cardId,
    verb,
    ...(payload === undefined ? {} : { payload }),
  });
}

export async function describeActionCard(
  agentId: string,
  cardId: string,
): Promise<ActionCardProposal | null> {
  return rpc<ActionCardProposal | null>("actionCards/describe", { agentId, cardId });
}
