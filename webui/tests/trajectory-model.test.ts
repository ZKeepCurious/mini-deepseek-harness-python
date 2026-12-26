import { describe, expect, it } from "vitest";
import { groupRows } from "../src/trajectory/model";
import type { EventEnvelope } from "../src/wire/types";

function ev(type: string, seq: number, data: Record<string, unknown>): EventEnvelope {
  return { type, seq, time: seq, data };
}

describe("groupRows workflow history", () => {
  it("projects retired tool-workflow events into read-only rows", () => {
    const events: EventEnvelope[] = [
      ev("turn/start", 0, { turn: 1 }),
      ev("tool-workflow/run-start", 1, { runId: "r1", name: "alpha" }),
      ev("tool-workflow/agent-start", 2, { runId: "r1", seq: 1, label: "worker", childId: "c1" }),
      ev("tool-workflow/agent-end", 3, { runId: "r1", seq: 1, outcome: "completed" }),
      ev("tool-workflow/run-end", 4, { runId: "r1", stopReason: "completed" }),
    ];
    const rows = groupRows(events).filter((row) => row.kind === "workflow-history");
    expect(rows).toHaveLength(4);
    expect(rows[0].summary).toContain("alpha");
    expect(rows[1].summary).toContain("worker");
    expect(rows[2].summary).toContain("completed");
    expect(rows[3].summary).toContain("工作流结束");
  });
});