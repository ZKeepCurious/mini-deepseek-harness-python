import { describe, expect, it } from "vitest";
import { BUILTIN_LOCALES, canonicalLocale, localeFromBrowser, t } from "../src/infra/locale";
import { matchShortcut, resolveShortcutAction } from "../src/infra/shortcuts";
import { canResumeQueue, statsPills } from "../src/infra/stats";

describe("locale", () => {
  it("ships eight product locales and maps pt regions to pt", () => {
    expect([...BUILTIN_LOCALES]).toEqual(["zh", "en", "ja", "es", "fr", "de", "ru", "pt"]);
    expect(canonicalLocale("pt-BR")).toBe("pt");
    expect(canonicalLocale("zh-CN")).toBe("zh");
    expect(canonicalLocale("xx")).toBe("en");
  });

  it("matches browser language list then falls back", () => {
    expect(localeFromBrowser(["pt-PT", "en"])).toBe("pt");
    expect(localeFromBrowser([])).toBe("en");
    expect(t("zh", "resumeQueue")).toBe("继续队列");
  });
});

describe("shortcuts", () => {
  it("matches web sidebar and cheatsheet combos", () => {
    expect(
      matchShortcut(
        { key: "b", altKey: true, shiftKey: false, metaKey: false, ctrlKey: true },
        { id: "toggle-sidebar", action: "layout.toggleSidebar", combo: "Mod+Alt+B", scope: "page" },
      ),
    ).toBe(true);
    expect(
      resolveShortcutAction(
        { key: "/", altKey: false, shiftKey: false, metaKey: true, ctrlKey: false },
        "page",
      ),
    ).toBe("layout.shortcuts");
  });

  it("ignores composing input", () => {
    expect(
      resolveShortcutAction(
        { key: "/", altKey: false, shiftKey: false, metaKey: true, ctrlKey: false, isComposing: true },
        "page",
      ),
    ).toBeNull();
  });
});

describe("stats pills", () => {
  it("hides activity when steps are missing or zero", () => {
    expect(statsPills(undefined).activity).toBeNull();
    expect(statsPills({ sessionStats: { steps: 0, turns: 2 } }).activity).toBeNull();
    expect(statsPills({ sessionStats: { steps: 3, turns: 1 } }).activity).toBe("1t / 3s");
  });

  it("hides compact speed when it cannot be computed and keeps tokenUsage independent", () => {
    const pills = statsPills(
      { sessionStats: { steps: 1, turns: 1 }, tokenUsage: { inputTokens: 10, outputTokens: 2 } },
      "compact",
    );
    expect(pills.speed).toBeNull();
    expect(pills.tokens).toBe("10 → 2");
  });

  it("shows context only when usage and capacity are both present", () => {
    expect(statsPills({ tokenUsage: { inputTokens: 50 } }).context).toBeNull();
    expect(statsPills({ tokenUsage: { inputTokens: 50, contextWindow: 100 } }).context).toBe("50%");
    expect(statsPills({ sessionStats: { steps: 1 } }).timeToFirstToken).toBeNull();
  });
});

describe("resume queue", () => {
  it("is idle empty-draft with queued items", () => {
    expect(canResumeQueue({ running: false, draftEmpty: true, queueLength: 1 })).toBe(true);
    expect(canResumeQueue({ running: true, draftEmpty: true, queueLength: 1 })).toBe(false);
    expect(canResumeQueue({ running: false, draftEmpty: false, queueLength: 1 })).toBe(false);
    expect(canResumeQueue({ running: false, draftEmpty: true, queueLength: 0 })).toBe(false);
  });
});
