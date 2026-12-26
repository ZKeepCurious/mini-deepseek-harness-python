import { describe, expect, it } from "vitest";
import { runWithConcurrencyLimit } from "../src/composer/fileUploadPool";

describe("runWithConcurrencyLimit", () => {
  it("never exceeds the configured parallelism", async () => {
    let inFlight = 0;
    let peak = 0;
    const unlocks: Array<() => void> = [];
    const items = [0, 1, 2, 3, 4];
    const run = runWithConcurrencyLimit(items, 2, async () => {
      inFlight += 1;
      peak = Math.max(peak, inFlight);
      await new Promise<void>((resolve) => {
        unlocks.push(resolve);
      });
      inFlight -= 1;
    });
    await new Promise<void>((resolve) => {
      setTimeout(resolve, 0);
    });
    expect(unlocks).toHaveLength(2);
    expect(peak).toBe(2);
    while (unlocks.length > 0) {
      const open = unlocks.shift();
      open?.();
      await new Promise<void>((resolve) => {
        setTimeout(resolve, 0);
      });
    }
    await run;
    expect(peak).toBe(2);
  });
});