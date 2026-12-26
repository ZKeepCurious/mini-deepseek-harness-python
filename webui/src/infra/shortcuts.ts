export type ShortcutScope = "page" | "editor" | "terminal" | "modal";

export interface ShortcutBinding {
  id: string;
  action: string;
  combo: string;
  scope: ShortcutScope;
  readonly?: boolean;
}

export const DEFAULT_SHORTCUTS: ShortcutBinding[] = [
  { id: "toggle-sidebar", action: "layout.toggleSidebar", combo: "Mod+Alt+B", scope: "page" },
  { id: "cheatsheet", action: "layout.shortcuts", combo: "Mod+/", scope: "page" },
  { id: "escape-layer", action: "overlay.escape", combo: "Escape", scope: "modal" },
];

export function isModified(event: { metaKey: boolean; ctrlKey: boolean }): boolean {
  return event.metaKey || event.ctrlKey;
}

export function matchShortcut(
  event: {
    key: string;
    altKey: boolean;
    shiftKey: boolean;
    metaKey: boolean;
    ctrlKey: boolean;
    isComposing?: boolean;
  },
  binding: ShortcutBinding,
): boolean {
  if (event.isComposing) return false;
  const parts = binding.combo.split("+");
  const wantMod = parts.includes("Mod");
  const wantAlt = parts.includes("Alt");
  const wantShift = parts.includes("Shift");
  const key = parts[parts.length - 1] ?? "";
  if (wantMod !== isModified(event)) return false;
  if (wantAlt !== event.altKey) return false;
  if (wantShift !== event.shiftKey) return false;
  return event.key === key || event.key.toLowerCase() === key.toLowerCase();
}

export function resolveShortcutAction(
  event: Parameters<typeof matchShortcut>[0],
  scope: ShortcutScope,
  bindings: ShortcutBinding[] = DEFAULT_SHORTCUTS,
): string | null {
  for (const binding of bindings) {
    if (binding.scope !== scope && !(scope === "page" && binding.scope === "modal")) continue;
    if (matchShortcut(event, binding)) return binding.action;
  }
  return null;
}
