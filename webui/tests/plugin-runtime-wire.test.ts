import { describe, expect, it, vi } from "vitest";
import { pluginRuntimeActivate } from "../src/wire/pluginRuntime";

describe("pluginRuntime wire", () => {
  it("wraps activate under typert request", async () => {
    const fetchImpl = vi.fn(async (_url, init) => {
      const body = JSON.parse((init as RequestInit).body as string);
      expect(body.payload).toEqual({
        args: {
          request: { sessionId: "s1", pluginId: "hello-bundle" },
        },
      });
      return new Response(
        JSON.stringify({
          type: "server-response",
          rpcId: body.rpcId,
          result: {
            ok: true,
            value: { runId: "r1", generation: 1, surface: { invoke: { operations: [] } } },
          },
        }),
        { status: 200 },
      );
    });
    const value = await pluginRuntimeActivate("s1", "hello-bundle", { fetchImpl });
    expect(value.runId).toBe("r1");
  });
});