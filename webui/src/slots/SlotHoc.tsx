import type { ReactNode } from "react";
import { useMemo } from "react";
import { useSyncExternalStore } from "react";
import { getSlotHocSnapshot, nestHocLayers, subscribeSlots } from "./registry";

export function SlotHoc<TContext>({
  name,
  context,
  entryKey,
  children,
  className,
}: {
  name: string;
  context: TContext;
  entryKey?: string;
  children: ReactNode;
  className?: string;
}): ReactNode {
  const layers = useSyncExternalStore(
    subscribeSlots,
    () => getSlotHocSnapshot<TContext>(name, entryKey),
    () => getSlotHocSnapshot<TContext>(name, entryKey),
  );

  const content = useMemo(() => {
    if (layers.length === 0) return children;
    const inner = (
      <span className="slot-hoc-inner" data-slot-children={name}>
        {children}
      </span>
    );
    return nestHocLayers(layers, context, inner);
  }, [layers, context, children]);

  return (
    <div className={className ?? "slot-hoc-root"} data-slot={name}>
      {content}
    </div>
  );
}