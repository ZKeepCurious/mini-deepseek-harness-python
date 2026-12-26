import { describe, expect, it } from "vitest";
import { getSlotListSnapshot, registerSlot } from "../src/slots/registry";

describe("ui slot registry", () => {
  it("orders list items by priority then order", () => {
    const releaseB = registerSlot("test.list", "list", {
      id: "b",
      order: 2,
      priority: 1,
      render: () => "b",
    });
    const releaseA = registerSlot("test.list", "list", {
      id: "a",
      order: 1,
      priority: 0,
      render: () => "a",
    });
    const ids = getSlotListSnapshot("test.list").map((item) => item.id);
    expect(ids).toEqual(["a", "b"]);
    releaseA();
    releaseB();
  });
});