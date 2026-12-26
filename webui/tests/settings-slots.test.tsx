import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SettingsDialog } from "../src/ui/SettingsDialog";
import { clearSlotsForTests, registerSlot } from "../src/slots/registry";
import type { SettingsNavExtraContext } from "../src/slots/bootstrap";
import { loadPreferences, resetPreferencesForTests } from "../src/app/uiPreferences";
import type { UseSettings } from "../src/app/useSettings";

const stubSettings = {
  snapshot: { hasDocument: true, namespaces: [], revision: 1 },
  error: null,
  conflict: null,
  openDocument: async () => undefined,
} as unknown as UseSettings;

afterEach(() => {
  clearSlotsForTests();
  resetPreferencesForTests();
});

describe("settings and sidebar slot mounts", () => {
  it("renders registered settings section footer items", () => {
    registerSlot("settings.section.general.footer", "list", {
      id: "demo.general",
      order: 0,
      render: () => <div>插件扩展行</div>,
    });
    render(
      <SettingsDialog
        open
        settings={stubSettings}
        preferences={loadPreferences()}
        onPreference={() => undefined}
        onClose={() => undefined}
        version="0.0-test"
      />,
    );
    expect(screen.getByText("插件扩展行")).toBeTruthy();
    expect(
      document.querySelector('[data-slot="settings.section.general.footer"]'),
    ).not.toBeNull();
    expect(
      document.querySelector('[data-slot-item="demo.general"]'),
    ).not.toBeNull();
  });

  it("exposes settings nav extra slot context to items", () => {
    registerSlot("settings.nav.extra", "list", {
      id: "demo.nav",
      order: 0,
      render: (ctx: SettingsNavExtraContext) => (
        <button type="button" onClick={() => ctx.setSection("plugins")}>
          去插件
        </button>
      ),
    });
    render(
      <SettingsDialog
        open
        settings={stubSettings}
        preferences={loadPreferences()}
        onPreference={() => undefined}
        onClose={() => undefined}
        version="0.0-test"
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "去插件" }));
    expect(screen.getByRole("button", { name: "插件" }).getAttribute("aria-current")).toBe(
      "page",
    );
  });
});