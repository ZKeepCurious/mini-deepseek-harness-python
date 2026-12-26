import { describe, expect, it } from "vitest";
import {
  clearSlotsForTests,
  getSlotChainSnapshot,
  getSlotHocSnapshot,
  nestHocLayers,
  registerChainSlot,
  registerHocSlot,
} from "../src/slots/registry";

describe("slot chain and hoc registry", () => {
  it("elects chain entries by ascending priority", () => {
    const releaseLate = registerChainSlot("test.chain", {
      id: "late",
      priority: 10,
      select: () => ({ tier: "late" }),
      render: () => "late",
    });
    const releaseEarly = registerChainSlot("test.chain", {
      id: "early",
      priority: 0,
      select: () => ({ tier: "early" }),
      render: () => "early",
    });
    const ordered = getSlotChainSnapshot("test.chain").map((item) => item.id);
    expect(ordered).toEqual(["early", "late"]);
    releaseEarly();
    releaseLate();
    clearSlotsForTests();
  });

  it("skips chain selectors that return null", () => {
    registerChainSlot("test.chain.null", {
      id: "skip",
      priority: 0,
      select: () => null,
      render: () => "skip",
    });
    registerChainSlot("test.chain.null", {
      id: "win",
      priority: 1,
      select: () => "ok",
      render: (_ctx, matched) => matched,
    });
    const items = getSlotChainSnapshot<string, string>("test.chain.null");
    let picked: string | null = null;
    for (const item of items) {
      const matched = item.select("ctx");
      if (matched !== null && matched !== undefined) {
        picked = item.render("ctx", matched) as string;
        break;
      }
    }
    expect(picked).toBe("ok");
    clearSlotsForTests();
  });

  it("nests hoc layers from lowest order outward", () => {
    registerHocSlot("test.hoc", {
      id: "outer",
      order: 0,
      render: (_ctx, children) => `outer(${String(children)})`,
    });
    registerHocSlot("test.hoc", {
      id: "inner",
      order: 1,
      render: (_ctx, children) => `inner(${String(children)})`,
    });
    const layers = getSlotHocSnapshot("test.hoc");
    const nested = nestHocLayers(layers, undefined, "core");
    expect(String(nested)).toBe("outer(inner(core))");
    clearSlotsForTests();
  });

  it("filters hoc layers by entry key", () => {
    registerHocSlot("test.hoc.keyed", {
      id: "wildcard",
      render: (_ctx, children) => children,
    });
    registerHocSlot("test.hoc.keyed", {
      id: "scoped",
      key: "plugins",
      render: () => "plugins-only",
    });
    expect(getSlotHocSnapshot("test.hoc.keyed").map((item) => item.id)).toEqual(["wildcard"]);
    expect(getSlotHocSnapshot("test.hoc.keyed", "plugins").map((item) => item.id)).toEqual([
      "wildcard",
      "scoped",
    ]);
    clearSlotsForTests();
  });
});