import { describe, expect, it } from "vitest";
import { allowsAction, parseRemoteAccessFrame } from "../src/wire/access";

describe("remote access wire", () => {
  it("parses baseline and upsert frames", () => {
    expect(parseRemoteAccessFrame({ type: "baseline", owner: true })).toEqual({
      type: "baseline",
      owner: true,
    });
    const upsert = parseRemoteAccessFrame({
      type: "upsert",
      grant: { resource: { kind: "session", id: "s1" }, actions: ["session/state"] },
    });
    expect(upsert?.type).toBe("upsert");
  });

  it("folds grants for allowsAction", () => {
    const frames = [
      {
        type: "baseline" as const,
        owner: false as const,
        grants: [{ resource: { kind: "session", id: "s1" }, actions: ["session/list"] }],
      },
    ];
    expect(allowsAction(frames, { kind: "session", id: "s1" }, "session/list")).toBe(true);
    expect(allowsAction(frames, { kind: "session", id: "s2" }, "session/list")).toBe(false);
  });
});