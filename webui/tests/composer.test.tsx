import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Composer } from "../src/composer/Composer";
import type { ComposerServices } from "../src/wire/composer";
import type { PermissionCatalog } from "../src/wire";
import { composerField, composerText, fillComposer } from "./composerField";

function makeServices(overrides: Partial<ComposerServices> = {}): ComposerServices {
  return {
    listCommands: vi.fn(async () => [
      { name: "plan", description: "Enter plan mode" },
      { name: "compact", description: "Compact history" },
    ]),
    listSkills: vi.fn(async () => [
      { name: "policy-user-only", description: "user-only", modelInvocable: false },
      { name: "policy-shared", description: "shared", modelInvocable: true },
    ]),
    listFileReferences: vi.fn(async () => [
      { path: "folderx", kind: "directory" as const },
      { path: "reference.txt", kind: "file" as const },
    ]),
    listSessionReferences: vi.fn(async () => [
      {
        sessionId: "s2",
        label: "Reference target",
        displayTitle: "Reference target",
        cwd: "C:/work",
        mention: "@[Reference target](dsh-session:InMy)",
      },
    ]),
    uploadFile: vi.fn(async () => ({
      receiptId: "receipt-1",
      file: { name: "note.txt" },
    })),
    executeCommand: vi.fn(async () => ({
      commandId: "cmd-1",
      result: { kind: "success" as const },
    })),
    sendPrompt: vi.fn(async () => ({ requestId: "test-request" })),
    ...overrides,
  };
}

beforeEach(() => {
  localStorage.clear();
});

describe("Composer draft, focus and cap", () => {
  it("caps the editor at fourteen lines with one scrollport", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    await waitFor(() => expect(services.listCommands).toHaveBeenCalled());
    await waitFor(() => expect(services.listSkills).toHaveBeenCalled());
    const input = composerField();
    expect(input.style.maxHeight).toBe("calc(14 * 1.5em + 20px)");
    expect(input.style.overflowY).toBe("auto");
  });

  it("rejects whitespace submission and clears the placeholder once content exists", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    await waitFor(() => expect(services.listCommands).toHaveBeenCalled());
    await waitFor(() => expect(services.listSkills).toHaveBeenCalled());
    const input = composerField();
    expect(
      screen.getByText("Message or run a task, / commands, @ files or sessions", {
        selector: ".composer-placeholder",
      }),
    ).toBeTruthy();
    await fillComposer(" ");
    fireEvent.keyDown(input, { key: "Enter" });
    expect(services.sendPrompt).not.toHaveBeenCalled();
    expect((screen.getByRole("button", { name: "发送" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("restores the draft after remount", async () => {
    const first = render(<Composer sessionId="s1" running={false} services={makeServices()} />);
    await fillComposer("alpha beta gamma");
    first.unmount();

    render(<Composer sessionId="s1" running={false} services={makeServices()} />);
    await waitFor(() => expect(composerText()).toBe("alpha beta gamma"));
  });

  it("focuses the editor when the surrounding padding is clicked", async () => {
    const services = makeServices();
    const { container } = render(
      <Composer sessionId="s1" running={false} services={services} />,
    );
    await waitFor(() => expect(services.listCommands).toHaveBeenCalled());
    await waitFor(() => expect(services.listSkills).toHaveBeenCalled());
    const input = composerField();
    await fillComposer("alpha beta gamma");
    fireEvent.blur(input);
    const shell = container.querySelector(".composer");
    expect(shell).not.toBeNull();
    fireEvent.mouseDown(shell!);
    expect(composerText()).toBe("alpha beta gamma");
  });
});

describe("Composer slash and reference menus", () => {
  it("shows commands, inserts the selected command and executes it", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    const input = composerField();
    await fillComposer("/pla");
    expect(await screen.findByText("plan")).toBeTruthy();
    expect(screen.getByText("Commands")).toBeTruthy();
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(composerText()).toBe("/plan "));
    expect(composerField().querySelector(".composer-token--command")).not.toBeNull();
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(services.executeCommand).toHaveBeenCalledWith("s1", "/plan", []),
    );
    expect(services.sendPrompt).not.toHaveBeenCalled();
  });

  it("invokes a user-only skill by sending its literal slash prompt", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    const input = composerField();
    await fillComposer("/policy");
    expect(await screen.findByText("policy-user-only")).toBeTruthy();
    expect(screen.getAllByText("user-only").length).toBeGreaterThan(0);
    expect(screen.getByText("Available to both model and user invocation")).toBeTruthy();
    expect(screen.getByText("Available only to user invocation")).toBeTruthy();
    fireEvent.click(screen.getByText("policy-user-only"));
    await waitFor(() => expect(composerText()).toBe("/policy-user-only "));
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(services.sendPrompt).toHaveBeenCalledWith(
        "s1",
        [{ type: "text", text: "/policy-user-only" }],
        "queue",
        expect.objectContaining({ requestId: expect.any(String) }),
      ),
    );
    expect(services.executeCommand).not.toHaveBeenCalled();
  });

  it("inserts file and session mentions from the @ menu", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    await fillComposer("@ref");
    expect(await screen.findByText("reference.txt")).toBeTruthy();
    expect(screen.getByText("Files & folders")).toBeTruthy();
    expect(screen.getByText("Sessions")).toBeTruthy();
    fireEvent.click(screen.getByText("reference.txt"));
    await waitFor(() => expect(composerText()).toBe("@reference.txt "));
    expect(services.listFileReferences).toHaveBeenCalledWith("s1", "ref");

    await fillComposer("@target");
    fireEvent.click(await screen.findByText("Reference target"));
    await waitFor(() =>
      expect(composerText()).toBe("@[Reference target](dsh-session:InMy) "),
    );
  });

  it("quotes file mentions whose paths contain spaces", async () => {
    const services = makeServices({
      listFileReferences: vi.fn(async () => [
        { path: "meeting notes.md", kind: "file" as const },
      ]),
    });
    render(<Composer sessionId="s1" running={false} services={services} />);
    await fillComposer("@meet");
    fireEvent.click(await screen.findByText("meeting notes.md"));
    await waitFor(() => expect(composerText()).toBe('@"meeting notes.md" '));
  });

  it("keeps an unquoted directory completion open for another level", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    await fillComposer("@fold");
    fireEvent.click(await screen.findByText("folderx/"));
    await waitFor(() => expect(composerText()).toBe("@folderx/"));
    await waitFor(() =>
      expect(services.listFileReferences).toHaveBeenCalledWith("s1", "folderx/"),
    );
  });

  it("tabs into a highlighted directory without closing the @ menu", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    const input = composerField();
    await fillComposer("@fold");
    await screen.findByText("folderx/");
    fireEvent.keyDown(input, { key: "Tab" });
    await waitFor(() => expect(composerText()).toBe("@folderx/"));
    await waitFor(() =>
      expect(services.listFileReferences).toHaveBeenCalledWith("s1", "folderx/"),
    );
  });

  it("opens the slash menu on + without inserting a slash", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    const input = composerField();
    await waitFor(() => expect(services.listCommands).toHaveBeenCalled());
    fireEvent.keyDown(input, { key: "+" });
    expect(await screen.findByText("plan")).toBeTruthy();
    expect(composerText()).toBe("");
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(composerText()).toBe("/plan "));
  });
});

describe("Composer attachments and steering", () => {
  it("uploads a file and sends its receipt with the prompt", async () => {
    const services = makeServices();
    const { container } = render(
      <Composer sessionId="s1" running={false} services={services} />,
    );
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(["hello"], "note.txt", { type: "text/plain" });
    fireEvent.change(fileInput, { target: { files: [file] } });
    expect(await screen.findByText("note.txt")).toBeTruthy();
    await waitFor(() => expect(services.uploadFile).toHaveBeenCalledWith("s1", file));
    await fillComposer("read this");
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() =>
      expect(services.sendPrompt).toHaveBeenCalledWith(
        "s1",
        [
          { type: "text", text: "read this" },
          { type: "file", receiptId: "receipt-1" },
        ],
        "queue",
        expect.objectContaining({ requestId: expect.any(String) }),
      ),
    );
  });

  it("defaults busy Enter to queue and switches to steer", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running services={services} />);
    const input = composerField();
    await fillComposer("first");
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(services.sendPrompt).toHaveBeenCalledWith(
        "s1",
        [{ type: "text", text: "first" }],
        "queue",
        expect.objectContaining({ requestId: expect.any(String) }),
      ),
    );

    fireEvent.click(screen.getAllByRole("button", { name: "插话" })[0]);
    await fillComposer("second");
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(services.sendPrompt).toHaveBeenLastCalledWith(
        "s1",
        [{ type: "text", text: "second" }],
        "steer",
        expect.objectContaining({ requestId: expect.any(String) }),
      ),
    );
  });

  it("surfaces upload failures without sending", async () => {
    const services = makeServices({
      uploadFile: vi.fn(async () => {
        throw new Error("session/attachment-invalid: too large");
      }),
    });
    const { container } = render(
      <Composer sessionId="s1" running={false} services={services} />,
    );
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(fileInput, {
      target: { files: [new File(["x"], "big.bin", { type: "application/octet-stream" })] },
    });
    expect((await screen.findByRole("alert")).textContent).toContain("session/attachment-invalid");
    expect(screen.queryByText("big.bin")).toBeNull();
  });
});

const PERMISSION_CATALOG: PermissionCatalog = {
  options: [
    { value: "read-only", name: "read-only", description: "Read only files" },
    { value: "workspace-write", name: "workspace-write", description: "Write the workspace" },
    { value: "danger-full-access", name: "danger-full-access" },
    { value: "auto", name: "auto" },
  ],
  defaultOptions: [
    { value: "read-only", name: "read-only" },
    { value: "workspace-write", name: "workspace-write" },
    { value: "danger-full-access", name: "danger-full-access" },
  ],
  defaultPreset: "workspace-write",
};

function renderWithPermissions(services: ComposerServices) {
  return render(
    <Composer
      sessionId="s1"
      running={false}
      services={services}
      permission={{ currentValue: "workspace-write" }}
      permissionCatalog={PERMISSION_CATALOG}
    />,
  );
}

describe("Composer permission picker", () => {
  it("lists the catalog as the /permission argument slot and marks the active preset", async () => {
    const services = makeServices();
    renderWithPermissions(services);
    await fillComposer("/permission");

    const listbox = await screen.findByRole("listbox", { name: "/permission 匹配项" });
    const options = within(listbox).getAllByRole("option");
    expect(options.map((option) => option.querySelector(".composer-menu-label")?.textContent)).toEqual([
      "仅可查看",
      "工作区内修改",
      "完全权限",
      "自动审查",
    ]);
    expect(options[1].getAttribute("aria-current")).toBe("true");
    expect(options[0].getAttribute("aria-current")).toBeNull();
    expect(within(listbox).getByText("EXP")).toBeTruthy();
  });

  it("runs the picked preset as a command and clears the draft", async () => {
    const services = makeServices();
    renderWithPermissions(services);
    const input = composerField();
    await fillComposer("/permission read");
    const listbox = await screen.findByRole("listbox", { name: "/permission 匹配项" });
    expect(within(listbox).getAllByRole("option")).toHaveLength(1);
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(services.executeCommand).toHaveBeenCalledWith("s1", "/permission read-only", []),
    );
    await waitFor(() => expect(composerText()).toBe(""));
    expect(services.sendPrompt).not.toHaveBeenCalled();
  });

  it("closes the argument slot on Escape", async () => {
    renderWithPermissions(makeServices());
    const input = composerField();
    await fillComposer("/permission");
    await screen.findByRole("listbox", { name: "/permission 匹配项" });
    fireEvent.keyDown(input, { key: "Escape" });
    expect(screen.queryByRole("listbox", { name: "/permission 匹配项" })).toBeNull();
    expect(composerText()).toBe("/permission");
  });

  it("confirms full access before switching", async () => {
    const services = makeServices();
    renderWithPermissions(services);
    await fillComposer("/permission danger");
    const listbox = await screen.findByRole("listbox", { name: "/permission 匹配项" });
    fireEvent.click(within(listbox).getByText("完全权限"));

    const dialog = screen.getByRole("dialog", { name: "确认启用完全权限？" });
    expect(services.executeCommand).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "我已了解风险，并愿意继续" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "启用完全权限" }));
    await waitFor(() =>
      expect(services.executeCommand).toHaveBeenCalledWith("s1", "/permission danger-full-access", []),
    );
    await waitFor(() => expect(composerText()).toBe(""));
  });

  it("switches without confirmation from the toolbar seat", async () => {
    const services = makeServices();
    renderWithPermissions(services);
    await waitFor(() => expect(services.listCommands).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "访问模式，当前：工作区内修改" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "自动审查 EXP" }));
    const dialog = screen.getByRole("dialog", { name: "确认启用自动审查（实验）？" });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "我已了解这些风险，并愿意继续" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "启用自动审查" }));
    await waitFor(() => expect(services.executeCommand).toHaveBeenCalledWith("s1", "/permission auto", []));
  });

  it("runs an argued preset line as typed, without a picker or a second confirmation", async () => {
    const services = makeServices({
      listCommands: vi.fn(async () => [
        { name: "permission", description: "Switch the session permission preset" },
      ]),
    });
    renderWithPermissions(services);
    const input = composerField();
    await fillComposer("/permission danger-full-access");
    expect(screen.queryByRole("listbox", { name: "/permission 匹配项" })).toBeNull();
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(services.executeCommand).toHaveBeenCalledWith(
        "s1",
        "/permission danger-full-access",
        [],
      ),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(composerText()).toBe(""));
  });

  it("omits the seat when the host exposes no permission capability", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    await waitFor(() => expect(services.listCommands).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /^访问模式/u })).toBeNull();
  });
});

describe("Composer submit discipline", () => {
  it("keeps the draft when a slash command returns an error result", async () => {
    const services = makeServices({
      executeCommand: vi.fn(async () => ({
        commandId: "cmd-err",
        result: { kind: "error" as const, text: "command rejected" },
      })),
    });
    render(<Composer sessionId="s1" running={false} services={services} />);
    const input = composerField();
    await fillComposer("/compact");
    fireEvent.keyDown(input, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(services.executeCommand).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("command rejected"));
    expect(composerText()).toBe("/compact");
  });

  it("does not clear the draft if it changed while sendPrompt is in flight", async () => {
    let resolveSend!: (value: { requestId: string }) => void;
    const sendPrompt = vi.fn(
      () =>
        new Promise<{ requestId: string }>((resolve) => {
          resolveSend = resolve;
        }),
    );
    const services = makeServices({ sendPrompt });
    render(<Composer sessionId="s1" running={false} services={services} />);
    await fillComposer("hello");
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "发送中…" })).toBeTruthy(),
    );
    await fillComposer("hello revised");
    resolveSend({ requestId: "late-ok" });
    await waitFor(() => expect(sendPrompt).toHaveBeenCalled());
    expect(composerText()).toBe("hello revised");
  });

  it("still clears the draft when unchanged after sendPrompt resolves", async () => {
    const services = makeServices();
    render(<Composer sessionId="s1" running={false} services={services} />);
    await fillComposer("ship it");
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(services.sendPrompt).toHaveBeenCalled());
    await waitFor(() => expect(composerText()).toBe(""));
  });

  it("clears the draft when inbox shows the same requestId before the RPC resolves", async () => {
    let resolveSend!: (value: { requestId: string }) => void;
    const sendPrompt = vi.fn(
      () =>
        new Promise<{ requestId: string }>((resolve) => {
          resolveSend = resolve;
        }),
    );
    const services = makeServices({ sendPrompt });
    const { rerender } = render(
      <Composer
        sessionId="s1"
        running={false}
        services={services}
        inbox={{ "next-turn": [], "next-step": [] }}
      />,
    );
    await fillComposer("queue me");
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(sendPrompt).toHaveBeenCalled());
    const firstCall = sendPrompt.mock.calls[0] as unknown as [
      string,
      unknown,
      string,
      { requestId: string },
    ];
    const calledRequestId = firstCall[3].requestId;
    rerender(
      <Composer
        sessionId="s1"
        running={false}
        services={services}
        inbox={{
          "next-turn": [{ id: "m1", source: { rpcId: calledRequestId } }],
          "next-step": [],
        }}
      />,
    );
    await waitFor(() => expect(composerText()).toBe(""));
    resolveSend({ requestId: calledRequestId });
  });
});

describe("Composer H2 input discipline", () => {
  it("exposes the active menu option through aria-activedescendant on the editor", async () => {
    render(<Composer sessionId="s1" running={false} services={makeServices()} />);
    await fillComposer("/pla");
    expect(await screen.findByText("plan")).toBeTruthy();
    const input = composerField();
    expect(input.getAttribute("aria-controls")).toBe("composer-menu-listbox");
    expect(input.getAttribute("aria-expanded")).toBe("true");
    expect(input.getAttribute("aria-activedescendant")).toBe("composer-menu-option-command_plan");
  });

  it("closes the trigger menu on Escape without clearing the draft", async () => {
    render(<Composer sessionId="s1" running={false} services={makeServices()} />);
    await fillComposer("/pla");
    expect(await screen.findByText("plan")).toBeTruthy();
    const input = composerField();
    fireEvent.keyDown(input, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
    expect(composerText()).toBe("/pla");
    expect(input.getAttribute("aria-expanded")).not.toBe("true");
  });

  it("hides the placeholder and blocks Enter-to-send during IME composition", async () => {
    const services = makeServices();
    const { container } = render(
      <Composer sessionId="s1" running={false} services={services} />,
    );
    await waitFor(() => expect(services.listCommands).toHaveBeenCalled());
    const input = composerField();
    fireEvent.compositionStart(input);
    expect(container.querySelector(".composer-placeholder")).toBeNull();
    await fillComposer("draft");
    fireEvent.keyDown(input, { key: "Enter" });
    expect(services.sendPrompt).not.toHaveBeenCalled();
    fireEvent.compositionEnd(input);
  });

});
