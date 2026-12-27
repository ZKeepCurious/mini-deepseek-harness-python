import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { TeamPanel } from "../src/ui/TeamPanel";

vi.mock("../src/wire/agentTeams", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/wire/agentTeams")>();
  return {
    ...actual,
    setAgentTeamEnabled: vi.fn(async () => undefined),
  };
});

import { setAgentTeamEnabled } from "../src/wire/agentTeams";

describe("TeamPanel", () => {
  it("shows tasks when team mode is enabled", () => {
    render(
      <TeamPanel
        sessionId="root-1"
        isRootSession
        projection={{
          enabled: true,
          tasks: [
            {
              id: "task-1",
              revision: 1,
              subject: "Ship",
              description: "",
              status: "pending",
              blockedBy: [],
              writeScopes: [],
              ready: true,
              writeScopeWarnings: [],
            },
          ],
        }}
      />,
    );
    expect(screen.getByText("共享任务")).toBeTruthy();
    expect(screen.getByText("Ship")).toBeTruthy();
  });

  it("calls setEnabled when toggling", () => {
    render(
      <TeamPanel
        sessionId="root-1"
        isRootSession
        projection={{ enabled: false, tasks: [] }}
      />,
    );
    fireEvent.click(screen.getByRole("checkbox"));
    expect(setAgentTeamEnabled).toHaveBeenCalledWith("root-1", true);
  });

  it("hides on child sessions", () => {
    const { container } = render(
      <TeamPanel sessionId="child" isRootSession={false} projection={{ enabled: true, tasks: [] }} />,
    );
    expect(container.firstChild).toBeNull();
  });
});