import type { ReactNode } from "react";
import { useSyncExternalStore } from "react";
import { getSlotListSnapshot, subscribeSlots } from "./registry";

export function SlotList<TContext>({
  name,
  context,
  className,
}: {
  name: string;
  context: TContext;
  className?: string;
}): ReactNode {
  const items = useSyncExternalStore(
    subscribeSlots,
    () => getSlotListSnapshot<TContext>(name),
    () => getSlotListSnapshot<TContext>(name),
  );
  if (items.length === 0) return null;
  return (
    <div className={className} data-slot={name}>
      {items.map((item) => (
        <span key={item.id} data-slot-item={item.id}>
          {item.render(context)}
        </span>
      ))}
    </div>
  );
}