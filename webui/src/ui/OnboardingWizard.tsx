import { useState } from "react";
import type { UseAccount } from "../app/useAccount";

const STORAGE_KEY = "miniharness.onboarding.dismissed";

export function onboardingDismissed(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function persistDismissed(): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, "1");
  } catch {
    /* ignore quota / private mode */
  }
}

export interface OnboardingWizardProps {
  account: UseAccount;
  hasProvider: boolean;
  onOpenModels: () => void;
  onDismiss: () => void;
}

export function OnboardingWizard({
  account,
  hasProvider,
  onOpenModels,
  onDismiss,
}: OnboardingWizardProps) {
  const [busy, setBusy] = useState(false);
  if (hasProvider) return null;
  const signedIn = account.view?.status === "credential-stored";
  if (signedIn) return null;

  const dismiss = (): void => {
    persistDismissed();
    onDismiss();
  };

  return (
    <div className="dialog-overlay onboarding-overlay">
      <div className="dialog onboarding-dialog" role="dialog" aria-label="首次设置">
        <div className="dialog-head">
          <h2 className="dialog-title">开始使用</h2>
        </div>
        <p className="dialog-description">
          登录 DeepSeek 账号或配置 API 密钥后才能发现模型。已有可用提供方时不会再弹出本向导。
        </p>
        {account.loginFailed && (
          <p className="dialog-error" role="alert">登录未能启动，请改用 API 密钥或稍后重试。</p>
        )}
        <div className="dialog-actions">
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() => {
              setBusy(true);
              void account.start().finally(() => setBusy(false));
            }}
          >
            {busy ? "启动登录…" : "登录 DeepSeek"}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => {
              persistDismissed();
              onOpenModels();
            }}
          >
            配置 API 密钥
          </button>
          <button type="button" className="btn ghost" onClick={dismiss}>
            稍后
          </button>
        </div>
      </div>
    </div>
  );
}
