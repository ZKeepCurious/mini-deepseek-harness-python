export type SubmissionSnapshot = {
  draft: string;
  attachmentsKey: string;
};

export function captureSubmissionSnapshot(
  draft: string,
  attachments: ReadonlyArray<{ key: string; receiptId: string | null }>,
): SubmissionSnapshot {
  return {
    draft,
    attachmentsKey: attachments
      .map((item) => `${item.key}\0${item.receiptId ?? ""}`)
      .join("\n"),
  };
}

export function submissionUnchanged(
  snap: SubmissionSnapshot,
  draft: string,
  attachments: ReadonlyArray<{ key: string; receiptId: string | null }>,
): boolean {
  const now = captureSubmissionSnapshot(draft.trim(), attachments);
  return snap.draft === now.draft && snap.attachmentsKey === now.attachmentsKey;
}