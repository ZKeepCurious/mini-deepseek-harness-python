import { describe, expect, it } from "vitest";
import {
  captureSubmissionSnapshot,
  submissionUnchanged,
} from "../src/composer/submissionSnapshot";

describe("submissionSnapshot", () => {
  it("detects draft and attachment drift independently", () => {
    const snap = captureSubmissionSnapshot("alpha", [
      { key: "a", receiptId: "r1" },
    ]);
    expect(
      submissionUnchanged(snap, "alpha", [{ key: "a", receiptId: "r1" }]),
    ).toBe(true);
    expect(submissionUnchanged(snap, "beta", [{ key: "a", receiptId: "r1" }])).toBe(
      false,
    );
    expect(
      submissionUnchanged(snap, "alpha", [{ key: "a", receiptId: "r2" }]),
    ).toBe(false);
  });
});