export const MAX_CONCURRENT_FILE_UPLOADS = 2;

export async function runWithConcurrencyLimit<T>(
  items: readonly T[],
  limit: number,
  worker: (item: T, index: number) => Promise<void>,
): Promise<void> {
  if (items.length === 0) return;
  let nextIndex = 0;
  const runSlot = async (): Promise<void> => {
    for (;;) {
      const index = nextIndex;
      nextIndex += 1;
      if (index >= items.length) return;
      await worker(items[index], index);
    }
  };
  const slots = Math.min(Math.max(1, limit), items.length);
  await Promise.all(Array.from({ length: slots }, () => runSlot()));
}