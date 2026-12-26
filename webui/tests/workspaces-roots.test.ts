import { describe, expect, it } from "vitest";
import { workspaceDirectoryRootsForSession } from "../src/wire/workspaces";

describe("workspaceDirectoryRootsForSession", () => {
  it("returns environment resource paths for attached sessions", () => {
    const roots = workspaceDirectoryRootsForSession(
      {
        items: [{
          workspaceId: "ws-1",
          path: "/main",
          title: "Main",
          sessionIds: ["s1"],
          defaultEnvironmentId: "env-1",
        }],
        environments: [{
          environmentId: "env-1",
          resources: [
            { kind: "dir", path: "/main" },
            { kind: "dir", path: "/extra" },
          ],
          createdAt: "t",
          updatedAt: "t",
        }],
        archivedSessionIds: [],
        pinnedSessionIds: [],
      },
      "s1",
    );
    expect(roots).toEqual(["/main", "/extra"]);
  });

  it("falls back to workspace path when no environment is listed", () => {
    const roots = workspaceDirectoryRootsForSession(
      {
        items: [{
          workspaceId: "ws-2",
          path: "D:\\proj",
          title: "P",
          sessionIds: ["s2"],
        }],
        archivedSessionIds: [],
        pinnedSessionIds: [],
      },
      "s2",
    );
    expect(roots).toEqual(["D:\\proj"]);
  });
});