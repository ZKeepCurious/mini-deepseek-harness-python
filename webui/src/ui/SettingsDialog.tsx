// Settings dialog shell: nav rail, section routing, banners and the config
// document action. Sections land slice by slice; the nav only lists the ones
// this build can actually operate.

import { useEffect, useMemo, useRef, useState } from "react";
import { SlotList } from "../slots/SlotList";
import type { SettingsSectionFooterContext } from "../slots/bootstrap";
import type { KeyboardEvent, ReactNode } from "react";
import type { UseSettings } from "../app/useSettings";
import type { UiPreferences } from "../app/uiPreferences";
import { SettingsGeneral } from "./SettingsGeneral";
import { SettingsModels } from "./SettingsModels";
import { SettingsAgentPresets } from "./SettingsAgentPresets";
import { SettingsPlugins } from "./SettingsPlugins";
import type { UseModelCatalog } from "../app/useModelCatalog";

export type SettingsSection = "account" | "general" | "models" | "presets" | "plugins";

export interface SettingsDialogProps {
  open: boolean;
  settings: UseSettings;
  preferences: UiPreferences;
  onPreference: (patch: Partial<UiPreferences>) => void;
  onClose: () => void;
  version: string;
  /** Account section exported by the account feature; absent while signed out. */
  accountSection?: ReactNode;
  /** Section the next open starts on; the general section when absent. */
  initialSection?: SettingsSection;
  modelCatalog?: UseModelCatalog;
  sessionId?: string | null;
}

const SECTIONS: { id: SettingsSection; label: string }[] = [
  { id: "account", label: "账号与余额" },
  { id: "general", label: "常规" },
  { id: "models", label: "模型" },
  { id: "presets", label: "Agent 预设" },
  { id: "plugins", label: "插件" },
];

export function SettingsDialog({
  open,
  settings,
  preferences,
  onPreference,
  onClose,
  version,
  accountSection,
  initialSection,
  modelCatalog,
  sessionId,
}: SettingsDialogProps) {
  const [section, setSection] = useState<SettingsSection>(initialSection ?? "general");
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const signedIn = accountSection !== undefined;

  useEffect(() => {
    if (!open) return;
    setSection(initialSection ?? "general");
    closeRef.current?.focus();
  }, [initialSection, open]);


  useEffect(() => {
    // Signing out removes the account section; the selected id no longer names a destination.
    if (!signedIn && section === "account") setSection("general");
  }, [section, signedIn]);

  const sectionFooterContext = useMemo(
    (): SettingsSectionFooterContext => ({
      section,
      sessionId: sessionId ?? null,
      canOpenConfigDocument: settings.snapshot?.hasDocument !== false,
      openConfigDocument: () => void settings.openDocument(),
    }),
    [section, sessionId, settings.snapshot?.hasDocument, settings.openDocument],
  );

  const navExtraContext = useMemo(
    () => ({ section, setSection }),
    [section],
  );

  if (!open) return null;

  const sections = signedIn ? SECTIONS : SECTIONS.filter((item) => item.id !== "account");

  const sectionFooter = (id: SettingsSection): ReactNode => (
    <SlotList
      name={`settings.section.${id}.footer`}
      context={{ ...sectionFooterContext, section: id }}
      className="settings-slot-footer"
    />
  );

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>): void => {
    if (event.key === "Escape") {
      event.stopPropagation();
      onClose();
    }
  };

  return (
    <div
      className="settings-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="settings-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="设置"
        ref={dialogRef}
        onKeyDown={onKeyDown}
      >
        <nav className="settings-nav" aria-label="设置分区">
          <div className="settings-nav-title">设置</div>
          {sections.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`settings-nav-item${section === item.id ? " active" : ""}`}
              aria-current={section === item.id ? "page" : undefined}
              onClick={() => setSection(item.id)}
            >
              {item.label}
            </button>
          ))}
          <SlotList
            name="settings.nav.extra"
            context={navExtraContext}
            className="settings-nav-extra"
          />
        </nav>

        <div className="settings-main">
          <header className="settings-header">
            <span className="settings-header-title">
              {SECTIONS.find((item) => item.id === section)?.label}
            </span>
            <span className="spacer" />
            <button
              type="button"
              className="btn small ghost"
              disabled={settings.snapshot?.hasDocument === false}
              onClick={() => void settings.openDocument()}
            >
              打开配置文件
            </button>
            <button ref={closeRef} type="button" className="btn small ghost" onClick={onClose}>
              关闭
            </button>
          </header>

          <div className="settings-body">
            {settings.error !== null && (
              <div className="settings-banner err" role="alert">
                {settings.error}
              </div>
            )}
            {settings.conflict !== null && (
              <div className="settings-banner warn" role="alert">
                配置已被其他客户端修改（revision {String(settings.conflict.actual ?? "?")}），已刷新，请重试。
              </div>
            )}

            {section === "account" && (
              <>
                {accountSection}
                {sectionFooter("account")}
              </>
            )}

            {section === "general" && (
              <>
                <SettingsGeneral
                  settings={settings}
                  preferences={preferences}
                  onPreference={onPreference}
                  version={version}
                />
                {sectionFooter("general")}
              </>
            )}

            {section === "models" && modelCatalog !== undefined && (
              <>
                <SettingsModels models={modelCatalog} settings={settings} />
                {sectionFooter("models")}
              </>
            )}

            {section === "presets" && (
              <>
                <SettingsAgentPresets sessionId={sessionId} />
                {sectionFooter("presets")}
              </>
            )}

            {section === "plugins" && (
              <>
                <SettingsPlugins settings={settings} />
                {sectionFooter("plugins")}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
