import { describe, expect, it } from "vitest";
import {
  applyObserveProjectionFrame,
  parseObserveEventFrame,
  parseObserveProjectionFrame,
  parseObserveStateFrame,
} from "../src/wire/observe";

describe("observe wire parsers", () => {
  it("parses ready and event frames", () => {
    expect(parseObserveEventFrame({ type: "ready" })).toEqual({ type: "ready" });
    const ev = parseObserveEventFrame({
      type: "event",
      event: { type: "user/message", seq: 0 },
    });
    expect(ev?.type === "event" ? ev.event.seq : null).toBe(0);
  });

  it("parses passive state", () => {
    expect(
      parseObserveStateFrame({
        cursor: 3,
        active: true,
        running: false,
        queue: [],
        pendingInput: null,
      }),
    ).toEqual({
      cursor: 3,
      active: true,
      running: false,
      queue: [],
      pendingInput: null,
    });
  });

  it("folds observe projection frames", () => {
    const next = applyObserveProjectionFrame(
      {},
      { type: "projection", key: "tokenUsage", value: { outputTokens: 2 }, seq: 1 },
    );
    expect(next.tokenUsage).toEqual({ outputTokens: 2 });
  });

  it("parses projection frames", () => {
    expect(parseObserveProjectionFrame({ type: "ready" })).toEqual({ type: "ready" });
    const proj = parseObserveProjectionFrame({
      type: "projection",
      key: "tokenUsage",
      value: { outputTokens: 1 },
      seq: 4,
    });
    expect(proj?.type === "projection" ? proj.key : null).toBe("tokenUsage");
  });
});