import type { ReactNode } from "react";

export type SlotCardinality = "list" | "single";

export type SlotItem<TContext = void> = {
  id: string;
  order?: number;
  priority?: number;
  render: (context: TContext) => ReactNode;
};

export type SlotChainItem<TContext = void, TMatched = unknown> = {
  id: string;
  priority?: number;
  select: (context: TContext) => TMatched | null | undefined;
  render: (context: TContext, matched: TMatched) => ReactNode;
};

export type SlotHocItem<TContext = void> = {
  id: string;
  order?: number;
  priority?: number;
  key?: string;
  render: (context: TContext, children: ReactNode) => ReactNode;
};

type ListSlotRecord = {
  kind: "list" | "single";
  items: SlotItem<unknown>[];
  snapshot: SlotItem<unknown>[];
};

type ChainSlotRecord = {
  kind: "chain";
  items: SlotChainItem<unknown, unknown>[];
  snapshot: SlotChainItem<unknown, unknown>[];
};

type HocSlotRecord = {
  kind: "hoc";
  items: SlotHocItem<unknown>[];
  snapshot: SlotHocItem<unknown>[];
};

type SlotRecord = ListSlotRecord | ChainSlotRecord | HocSlotRecord;

const slots = new Map<string, SlotRecord>();
const listeners = new Set<() => void>();

function notify(): void {
  for (const listener of listeners) listener();
}

function sortedListItems(items: SlotItem<unknown>[]): SlotItem<unknown>[] {
  return [...items].sort((left, right) => {
    const priorityDelta = (left.priority ?? 0) - (right.priority ?? 0);
    if (priorityDelta !== 0) return priorityDelta;
    return (left.order ?? 0) - (right.order ?? 0);
  });
}

function sortedChainItems(items: SlotChainItem<unknown, unknown>[]): SlotChainItem<unknown, unknown>[] {
  return items
    .map((item, index) => ({ item, index }))
    .sort((left, right) => {
      const priorityDelta = (left.item.priority ?? 0) - (right.item.priority ?? 0);
      if (priorityDelta !== 0) return priorityDelta;
      return left.index - right.index;
    })
    .map(({ item }) => item);
}

function sortedHocItems(items: SlotHocItem<unknown>[]): SlotHocItem<unknown>[] {
  return items
    .map((item, index) => ({ item, index }))
    .sort((left, right) => {
      const orderDelta = (left.item.order ?? 0) - (right.item.order ?? 0);
      if (orderDelta !== 0) return orderDelta;
      const priorityDelta = (left.item.priority ?? 0) - (right.item.priority ?? 0);
      if (priorityDelta !== 0) return priorityDelta;
      return left.index - right.index;
    })
    .map(({ item }) => item);
}

export function subscribeSlots(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const EMPTY_LIST_SNAPSHOT: SlotItem<unknown>[] = [];
const EMPTY_CHAIN_SNAPSHOT: SlotChainItem<unknown, unknown>[] = [];
const EMPTY_HOC_SNAPSHOT: SlotHocItem<unknown>[] = [];

function refreshListSnapshot(record: ListSlotRecord): void {
  record.snapshot = sortedListItems(record.items);
}

function refreshChainSnapshot(record: ChainSlotRecord): void {
  record.snapshot = sortedChainItems(record.items);
}

function refreshHocSnapshot(record: HocSlotRecord): void {
  record.snapshot = sortedHocItems(record.items);
}

export function registerSlot<TContext>(
  name: string,
  cardinality: SlotCardinality,
  item: SlotItem<TContext>,
): () => void {
  const kind = cardinality;
  const existing = slots.get(name);
  const record: ListSlotRecord =
    existing === undefined
      ? { kind, items: [], snapshot: EMPTY_LIST_SNAPSHOT }
      : (existing as ListSlotRecord);
  if (record.kind !== "list" && record.kind !== "single") {
    throw new Error(`slot ${name} cardinality mismatch`);
  }
  if (record.kind !== kind) {
    throw new Error(`slot ${name} cardinality mismatch`);
  }
  if (record.items.some((entry) => entry.id === item.id)) {
    throw new Error(`slot ${name} already has item ${item.id}`);
  }
  record.items.push(item as SlotItem<unknown>);
  refreshListSnapshot(record);
  slots.set(name, record);
  notify();
  return () => {
    const current = slots.get(name);
    if (current === undefined || (current.kind !== "list" && current.kind !== "single")) return;
    current.items = current.items.filter((entry) => entry.id !== item.id);
    if (current.items.length === 0) {
      slots.delete(name);
    } else {
      refreshListSnapshot(current);
      slots.set(name, current);
    }
    notify();
  };
}

export function registerChainSlot<TContext, TMatched>(
  name: string,
  item: SlotChainItem<TContext, TMatched>,
): () => void {
  const existing = slots.get(name);
  const record: ChainSlotRecord =
    existing === undefined
      ? { kind: "chain", items: [], snapshot: EMPTY_CHAIN_SNAPSHOT }
      : (existing as ChainSlotRecord);
  if (record.kind !== "chain") {
    throw new Error(`slot ${name} cardinality mismatch`);
  }
  if (record.items.some((entry) => entry.id === item.id)) {
    throw new Error(`slot ${name} already has item ${item.id}`);
  }
  record.items.push(item as SlotChainItem<unknown, unknown>);
  refreshChainSnapshot(record);
  slots.set(name, record);
  notify();
  return () => {
    const current = slots.get(name);
    if (current === undefined || current.kind !== "chain") return;
    current.items = current.items.filter((entry) => entry.id !== item.id);
    if (current.items.length === 0) {
      slots.delete(name);
    } else {
      refreshChainSnapshot(current);
      slots.set(name, current);
    }
    notify();
  };
}

export function registerHocSlot<TContext>(name: string, item: SlotHocItem<TContext>): () => void {
  const existing = slots.get(name);
  const record: HocSlotRecord =
    existing === undefined
      ? { kind: "hoc", items: [], snapshot: EMPTY_HOC_SNAPSHOT }
      : (existing as HocSlotRecord);
  if (record.kind !== "hoc") {
    throw new Error(`slot ${name} cardinality mismatch`);
  }
  if (record.items.some((entry) => entry.id === item.id)) {
    throw new Error(`slot ${name} already has item ${item.id}`);
  }
  record.items.push(item as SlotHocItem<unknown>);
  refreshHocSnapshot(record);
  slots.set(name, record);
  notify();
  return () => {
    const current = slots.get(name);
    if (current === undefined || current.kind !== "hoc") return;
    current.items = current.items.filter((entry) => entry.id !== item.id);
    if (current.items.length === 0) {
      slots.delete(name);
    } else {
      refreshHocSnapshot(current);
      slots.set(name, current);
    }
    notify();
  };
}

export function getSlotListSnapshot<TContext>(name: string): SlotItem<TContext>[] {
  const record = slots.get(name);
  if (record === undefined || (record.kind !== "list" && record.kind !== "single")) {
    return EMPTY_LIST_SNAPSHOT as SlotItem<TContext>[];
  }
  return record.snapshot as SlotItem<TContext>[];
}

export function getSlotSingleSnapshot<TContext>(name: string): SlotItem<TContext> | null {
  const record = slots.get(name);
  if (record === undefined || record.kind !== "single") return null;
  return (record.snapshot[0] as SlotItem<TContext> | undefined) ?? null;
}

export function getSlotChainSnapshot<TContext, TMatched>(
  name: string,
): SlotChainItem<TContext, TMatched>[] {
  const record = slots.get(name);
  if (record === undefined || record.kind !== "chain") {
    return EMPTY_CHAIN_SNAPSHOT as SlotChainItem<TContext, TMatched>[];
  }
  return record.snapshot as SlotChainItem<TContext, TMatched>[];
}

export function getSlotHocSnapshot<TContext>(
  name: string,
  entryKey?: string,
): SlotHocItem<TContext>[] {
  const record = slots.get(name);
  if (record === undefined || record.kind !== "hoc") {
    return EMPTY_HOC_SNAPSHOT as SlotHocItem<TContext>[];
  }
  const filtered = record.snapshot.filter(
    (item) => item.key === undefined || item.key === entryKey,
  );
  return filtered as SlotHocItem<TContext>[];
}

export function nestHocLayers<TContext>(
  layers: SlotHocItem<TContext>[],
  context: TContext,
  inner: ReactNode,
): ReactNode {
  let node = inner;
  for (let index = layers.length - 1; index >= 0; index -= 1) {
    node = layers[index].render(context, node);
  }
  return node;
}

export function clearSlotsForTests(): void {
  slots.clear();
  notify();
}