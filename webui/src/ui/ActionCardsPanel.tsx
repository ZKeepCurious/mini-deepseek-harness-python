import { useMemo, useState } from "react";
import {
  actOnActionCard,
  actionCardsViewOf,
  type ActionCardProposal,
} from "../wire/actionCards";

interface Props {
  agentId: string;
  projection: unknown;
}

const PAGE_SLOTS = ["sidebar-right", "page", "sidebar-left"] as const;

function verbsOf(proposal: ActionCardProposal, phase: string | undefined): string[] {
  if (proposal.action === "enable_official_plugin") {
    if (phase === "unconfirmed") return ["approve", "dismiss"];
    if (phase === undefined || phase === "approved") return ["enable", "dismiss"];
    return ["dismiss"];
  }
  if (proposal.action === "create_personalized_page") {
    if (phase === "installed" || phase === "kept") return ["undo", "dismiss"];
    if (phase === "removed") return ["restore", "dismiss"];
    if (phase === "cancelled") return ["dismiss"];
    return ["create", "cancel", "dismiss"];
  }
  return ["dismiss"];
}

export function ActionCardsPanel({ agentId, projection }: Props) {
  const view = useMemo(() => actionCardsViewOf(projection), [projection]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [location, setLocation] = useState<string>("sidebar-right");
  const cards = Object.values(view.proposals);
  if (cards.length === 0) return null;

  const act = async (cardId: string, verb: string): Promise<void> => {
    setBusy(cardId);
    setError(null);
    try {
      const payload = verb === "create" ? { location } : undefined;
      const result = await actOnActionCard(agentId, cardId, verb, payload);
      if (result.status === "refused") {
        setError(result.reason ?? "refused");
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="action-cards" aria-label="行动卡">
      {error !== null && <div className="settings-banner err" role="alert">{error}</div>}
      {cards.map((card) => {
        const decision = view.decisions[card.cardId];
        const verbs = verbsOf(card, decision?.phase);
        return (
          <article key={card.cardId} className="action-card">
            <header>
              <strong>{card.title}</strong>
              {decision !== undefined && (
                <span className="settings-badge">{decision.phase}</span>
              )}
            </header>
            <p className="dim">{card.brief}</p>
            {card.action === "create_personalized_page" && verbs.includes("create") && (
              <label className="action-card-slot">
                位置
                <select value={location} onChange={(event) => setLocation(event.target.value)}>
                  {PAGE_SLOTS.map((slot) => (
                    <option key={slot} value={slot}>{slot}</option>
                  ))}
                </select>
              </label>
            )}
            <div className="action-card-actions">
              {verbs.map((verb) => (
                <button
                  key={verb}
                  type="button"
                  className="btn small"
                  disabled={busy === card.cardId}
                  onClick={() => void act(card.cardId, verb)}
                >
                  {verb}
                </button>
              ))}
            </div>
          </article>
        );
      })}
    </div>
  );
}
