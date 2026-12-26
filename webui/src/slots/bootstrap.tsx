import { registerSlot } from "./registry";
import type { SettingsSection } from "../ui/SettingsDialog";

export type ComposerToolbarSlotContext = {
  disabled: boolean;
  openFilePicker: () => void;
};

export type SettingsSectionFooterContext = {
  section: SettingsSection;
  sessionId: string | null;
  canOpenConfigDocument: boolean;
  openConfigDocument: () => void;
};

export type SidebarFooterSlotContext = {
  sessionId: string | null;
  home: string | undefined;
};

export type SettingsNavExtraContext = {
  section: SettingsSection;
  setSection: (section: SettingsSection) => void;
};

export type ComposerFrameSlotContext = {
  sessionId: string | null;
  disabled: boolean;
};

export type ConversationEmptySlotContext = {
  blankSession: boolean;
};

let bootstrapped = false;

export function bootstrapUiSlots(): void {
  if (bootstrapped) return;
  bootstrapped = true;
  registerSlot<ComposerToolbarSlotContext>("conversation.composer.toolbar", "list", {
    id: "core.attach-files",
    order: 0,
    render(ctx) {
      return (
        <button
          type="button"
          className="btn small ghost"
          disabled={ctx.disabled}
          onClick={ctx.openFilePicker}
        >
          Add files or run commands
        </button>
      );
    },
  });
}