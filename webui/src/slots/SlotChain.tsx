import type { ReactNode } from "react";
import { useMemo } from "react";
import { useSyncExternalStore } from "react";
import { getSlotChainSnapshot, subscribeSlots } from "./registry";

export function SlotChain<TContext, TMatched>({
  name,
  context,
  fallback,
  className,
}: {
  name: string;
  context: TContext;
  fallback: ReactNode;
  className?: string;
}): ReactNode {
  const items = useSyncExternalStore(
    subscribeSlots,
    () => getSlotChainSnapshot<TContext, TMatched>(name),
    () => getSlotChainSnapshot<TContext, TMatched>(name),
  );

  const election = useMemo(() => {
    for (const item of items) {
      const matched = item.select(context);
      if (matched !== null && matched !== undefined) {
        return { item, matched };
      }
    }
    return null;
  }, [items, context]);

  if (election === null) {
    return (
      <div className={className ?? "slot-chain-root"} data-slot={name} data-chain-fallback="">
        {fallback}
      </div>
    );
  }

  return (
    <div
      className={className ?? "slot-chain-root"}
      data-slot={name}
      data-slot-item={election.item.id}
    >
      {election.item.render(context, election.matched)}
    </div>
  );
}