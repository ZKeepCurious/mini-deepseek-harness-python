import { describe, expect, it, vi } from "vitest";
import { readJobOutputPreview } from "../src/wire/job-follow";
import type { StreamHandle } from "../src/wire/mux";

function fakeStream(frames: unknown[]): StreamHandle {
  let index = 0;
  return {
    streamId: "s1",
    send: () => {
      throw new Error("unexpected send");
    },
    endUplink: () => undefined,
    close: () => undefined,
    next: () => {
      if (index >= frames.length) {
        return Promise.resolve({ type: "end", streamId: "s1" });
      }
      const value = frames[index];
      index += 1;
      return Promise.resolve({ type: "item", streamId: "s1", value });
    },
  };
}

describe("readJobOutputPreview", () => {
  it("collects output frames until status", async () => {
    const openStream = vi.fn((endpoint: string, payload: unknown) => {
      expect(endpoint).toBe("job/follow");
      expect(payload).toEqual({ args: { sessionId: "sess-1", jobId: "job-1" } });
      return fakeStream([
        { type: "opened", job: { id: "job-1" }, from: 0 },
        { type: "output", chunks: [{ at: 0, text: "hello " }, { at: 6, text: "world" }] },
        { type: "status", job: { id: "job-1", status: "completed" } },
      ]);
    });

    const text = await readJobOutputPreview(openStream, "sess-1", "job-1");
    expect(text).toBe("hello world");
    expect(openStream).toHaveBeenCalledOnce();
  });
});