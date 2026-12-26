import { useCallback, useEffect, useState } from "react";
import {
  checkWorkspaceResources,
  updateWorkspaceEnvironment,
  type WorkspaceResourceDir,
} from "../wire/workspace-environment";
import type { EnvironmentView, WorkspaceView } from "../wire/workspaces";

interface Props {
  open: boolean;
  workspace: WorkspaceView;
  environment: EnvironmentView | undefined;
  onClose: () => void;
}

export function EditWorkspaceEnvironmentDialog({
  open,
  workspace,
  environment,
  onClose,
}: Props) {
  const [rows, setRows] = useState<WorkspaceResourceDir[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);

  useEffect(() => {
    if (!open) return;
    const resources = environment?.resources ?? [{ kind: "dir", path: workspace.path }];
    setRows(resources.map((item) => ({ kind: "dir", path: item.path })));
    setDraft("");
    setError(null);
    setWarnings([]);
  }, [environment, open, workspace.path]);

  const save = useCallback(async () => {
    if (environment === undefined) {
      setError("该工作区尚无环境记录，无法编辑目录。");
      return;
    }
    const resources = rows.filter((row) => row.path.trim() !== "");
    if (resources.length === 0) {
      setError("至少保留一个项目目录。");
      return;
    }
    setBusy(true);
    setError(null);
    setWarnings([]);
    try {
      const unavailable = await checkWorkspaceResources(resources);
      if (unavailable.length > 0) {
        setWarnings(
          unavailable.map((item) => `${item.path}: ${item.reason}`),
        );
      }
      await updateWorkspaceEnvironment(environment.environmentId, resources);
      onClose();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }, [environment, onClose, rows]);

  if (!open) return null;

  return (
    <div
      className="directory-picker-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="directory-picker-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={`编辑工作区 ${workspace.title}`}
      >
        <header className="directory-picker-header">
          <span>编辑目录 — {workspace.title}</span>
          <button type="button" className="btn small ghost" onClick={onClose}>
            关闭
          </button>
        </header>
        {error !== null && (
          <div className="directory-picker-error" role="alert">
            {error}
          </div>
        )}
        {warnings.length > 0 && (
          <ul className="directory-picker-error">
            {warnings.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        )}
        <ul className="directory-picker-entries">
          {rows.map((row, index) => (
            <li key={`${row.path}-${index}`} className="directory-picker-entry">
              <span className="mono" title={row.path}>
                {row.path}
              </span>
              <button
                type="button"
                className="btn small ghost"
                disabled={busy || rows.length <= 1}
                onClick={() => {
                  setRows((current) => current.filter((_, i) => i !== index));
                }}
              >
                移除
              </button>
            </li>
          ))}
        </ul>
        <AddResourceRow
          draft={draft}
          setDraft={setDraft}
          disabled={busy}
          onAdd={() => {
            const path = draft.trim();
            if (path === "") return;
            setRows((current) => [...current, { kind: "dir", path }]);
            setDraft("");
          }}
        />
        <footer className="directory-picker-header">
          <button type="button" className="btn small" disabled={busy} onClick={() => void save()}>
            保存
          </button>
        </footer>
      </div>
    </div>
  );
}

function AddResourceRow({
  draft,
  setDraft,
  disabled,
  onAdd,
}: {
  draft: string;
  setDraft: (value: string) => void;
  disabled: boolean;
  onAdd: () => void;
}) {
  return (
    <div className="directory-picker-header">
      <input
        className="input"
        type="text"
        placeholder="绝对路径，回车添加"
        value={draft}
        disabled={disabled}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            onAdd();
          }
        }}
      />
      <button type="button" className="btn small ghost" disabled={disabled} onClick={onAdd}>
        添加
      </button>
    </div>
  );
}