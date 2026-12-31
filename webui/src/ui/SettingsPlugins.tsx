import { useCallback, useEffect, useMemo, useState } from "react";
import type { UseSettings } from "../app/useSettings";
import {
  inspectPlugin,
  installBundle,
  listPlugins,
  setPluginEnabled,
  type InspectResult,
  type PluginInfo,
} from "../wire/pluginManager";
import {
  listPluginIndexes,
  searchPluginMarket,
  setPluginIndexes,
  type PluginMarketEntry,
  type PluginMarketIndex,
} from "../wire/pluginMarket";
import { previewMcpImport, type McpImportPreview } from "../wire/mcp";
import { SettingsNamespaceForm } from "./SettingsNamespaceForm";
import { PluginRuntimeDebug } from "./PluginRuntimeDebug";

interface Props {
  settings: UseSettings;
}

function titleOf(value: unknown): string | undefined {
  if (typeof value === "string" && value !== "") return value;
  if (typeof value === "object" && value !== null) {
    const row = value as Record<string, unknown>;
    if (typeof row.zh === "string") return row.zh;
    if (typeof row.en === "string") return row.en;
  }
  return undefined;
}

export function SettingsPlugins({ settings }: Props) {
  const [plugins, setPlugins] = useState<PluginInfo[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [spec, setSpec] = useState("");
  const [inspection, setInspection] = useState<InspectResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [indexes, setIndexes] = useState<PluginMarketIndex[]>([]);
  const [indexUrl, setIndexUrl] = useState("");
  const [query, setQuery] = useState("");
  const [market, setMarket] = useState<PluginMarketEntry[]>([]);
  const [mcpPath, setMcpPath] = useState("");
  const [mcpPreview, setMcpPreview] = useState<McpImportPreview | null>(null);
  const [expandedNs, setExpandedNs] = useState<Record<string, boolean>>({});

  const refreshPlugins = useCallback(async () => {
    const rows = await listPlugins();
    setPlugins(rows);
  }, []);

  const refreshIndexes = useCallback(async () => {
    const rows = await listPluginIndexes();
    setIndexes(rows);
    if (rows[0] !== undefined && indexUrl === "") setIndexUrl(rows[0].url);
  }, [indexUrl]);

  useEffect(() => {
    void refreshPlugins().catch((caught: unknown) => {
      setError(caught instanceof Error ? caught.message : String(caught));
    });
    void refreshIndexes().catch(() => {
      setIndexes([]);
    });
  }, [refreshIndexes, refreshPlugins]);

  const managed = useMemo(
    () => plugins.filter((row) => row.patchId !== undefined),
    [plugins],
  );
  const discovered = useMemo(
    () => plugins.filter((row) => row.patchId === undefined),
    [plugins],
  );
  const selectedRow = plugins.find((row) => row.entryId === selected) ?? null;
  const selectedNs = selectedRow?.patchId;
  const namespace = settings.snapshot?.namespaces.find((view) => view.ns === selectedNs);

  const runInspect = async (): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      setInspection(await inspectPlugin(spec.trim()));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  };

  const runInstall = async (target: string, expected?: { name?: string; version?: string }): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      const result = await installBundle(target, {
        requestId: crypto.randomUUID(),
        expected,
      });
      if (result.application === "failed") {
        setError(result.error?.code ?? "install failed");
      }
      await refreshPlugins();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="settings-plugins">
      <p className="settings-section-lead">
        左侧区分已管理与发现的条目。安装只接受 <code>path:</code> 或 <code>python:</code>；
        npm / git / tarball 预检拒绝。MCP 导入只预览，确认前不启进程。
      </p>
      {error !== null && (
        <div className="settings-banner err" role="alert">{error}</div>
      )}
      <div className="settings-plugins-panes">
        <div className="settings-plugins-list">
          <h3>已管理</h3>
          {managed.length === 0 && <p className="dim">没有可写 profile 行。</p>}
          {managed.map((row) => (
            <button
              key={row.entryId}
              type="button"
              className={`settings-plugin-pick${selected === row.entryId ? " active" : ""}`}
              onClick={() => setSelected(row.entryId)}
            >
              <span>{row.patchId ?? row.moduleName}</span>
              <span className={`settings-badge${row.enabled ? " on" : ""}`}>
                {row.enabled ? "启用" : "停用"}
              </span>
            </button>
          ))}
          <h3>发现</h3>
          {discovered.length === 0 && <p className="dim">没有只读发现项。</p>}
          {discovered.map((row) => (
            <button
              key={row.entryId}
              type="button"
              className={`settings-plugin-pick${selected === row.entryId ? " active" : ""}`}
              onClick={() => setSelected(row.entryId)}
            >
              <span>{row.moduleName}</span>
              <span className="settings-badge">{row.readOnlyReason ?? "只读"}</span>
            </button>
          ))}
        </div>
        <div className="settings-plugins-detail">
          {selectedRow === null && <p className="dim">选择左侧一条查看动作与配置。</p>}
          {selectedRow !== null && (
            <>
              <p>
                <strong>{selectedRow.patchId ?? selectedRow.moduleName}</strong>
                <span className="dim"> · {selectedRow.moduleName}</span>
              </p>
              {selectedRow.patchId !== undefined && (
                <button
                  type="button"
                  className="btn small"
                  disabled={busy}
                  onClick={() => {
                    void setPluginEnabled(selectedRow.entryId, !selectedRow.enabled)
                      .then(() => refreshPlugins());
                  }}
                >
                  {selectedRow.enabled ? "停用" : "启用"}
                </button>
              )}
              {namespace !== undefined && (
                <SettingsNamespaceForm
                  view={namespace}
                  writable={settings.snapshot?.writable ?? false}
                  busy={settings.busyNs === namespace.ns}
                  onMutate={settings.mutate}
                />
              )}
            </>
          )}
        </div>
      </div>

      <section className="settings-plugins-install">
        <h3>安装</h3>
        <p className="dim">规格形如 path:绝对目录 或 python:模块路径。预检不跑脚本。</p>
        <div className="settings-plugins-install-row">
          <input
            className="input"
            value={spec}
            onChange={(event) => setSpec(event.target.value)}
            placeholder="path:/abs/plugin 或 python:package.module"
          />
          <button type="button" className="btn small" disabled={busy || spec.trim() === ""} onClick={() => void runInspect()}>
            预检
          </button>
        </div>
        {inspection?.status === "refused" && (
          <div className="settings-banner warn" role="status">
            {inspection.problem}: {inspection.reason}
          </div>
        )}
        {inspection?.status === "accepted" && (
          <div className="settings-banner">
            <div>{inspection.name} {inspection.version ?? ""} · {inspection.kind}</div>
            {inspection.description !== undefined && <p className="dim">{inspection.description}</p>}
            <button
              type="button"
              className="btn small"
              disabled={busy}
              onClick={() => void runInstall(spec.trim(), {
                name: inspection.name,
                version: inspection.version,
              })}
            >
              确认安装
            </button>
          </div>
        )}
      </section>

      <section className="settings-plugins-market">
        <h3>市场</h3>
        <div className="settings-plugins-install-row">
          <input
            className="input"
            value={indexUrl}
            onChange={(event) => setIndexUrl(event.target.value)}
            placeholder="https://…/index.json"
          />
          <button
            type="button"
            className="btn small"
            disabled={busy || indexUrl.trim() === ""}
            onClick={() => {
              const urls = [...new Set([...indexes.map((item) => item.url), indexUrl.trim()])];
              void setPluginIndexes(urls)
                .then(() => refreshIndexes())
                .catch((caught: unknown) => {
                  setError(caught instanceof Error ? caught.message : String(caught));
                });
            }}
          >
            保存索引
          </button>
        </div>
        <div className="settings-plugins-install-row">
          <input
            className="input"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索插件"
          />
          <button
            type="button"
            className="btn small"
            disabled={busy || indexUrl.trim() === ""}
            onClick={() => {
              void searchPluginMarket(indexUrl.trim(), { text: query, refresh: true })
                .then((result) => setMarket(result.entries))
                .catch((caught: unknown) => {
                  setError(caught instanceof Error ? caught.message : String(caught));
                  setMarket([]);
                });
            }}
          >
            搜索
          </button>
        </div>
        {market.map((entry) => {
          const version = entry.versions[0];
          const install = version?.install;
          const python = install?.kind === "python" && typeof install.module === "string";
          return (
            <div key={entry.name} className="settings-plugin-market-row">
              <span>{titleOf(entry.title) ?? entry.name}</span>
              <span className="dim">{entry.installation?.status ?? "not-installed"}</span>
              {python && (
                <button
                  type="button"
                  className="btn small"
                  disabled={busy}
                  onClick={() => void runInstall(`python:${install.module}`, { name: entry.name })}
                >
                  安装 Python 模块
                </button>
              )}
              {!python && (
                <span className="dim">npm/git 安装在 Python 载体上拒绝</span>
              )}
            </div>
          );
        })}
      </section>

      <PluginRuntimeDebug />

      <section className="settings-plugins-mcp">
        <h3>MCP 导入预览</h3>
        <p className="dim">读取 Claude / Kimi JSON 或 YAML。未确认项不会启动子进程。</p>
        <div className="settings-plugins-install-row">
          <input
            className="input"
            value={mcpPath}
            onChange={(event) => setMcpPath(event.target.value)}
            placeholder="绝对路径 /abs/mcp.json"
          />
          <button
            type="button"
            className="btn small"
            disabled={busy || mcpPath.trim() === ""}
            onClick={() => {
              void previewMcpImport(mcpPath.trim())
                .then(setMcpPreview)
                .catch((caught: unknown) => {
                  setError(caught instanceof Error ? caught.message : String(caught));
                  setMcpPreview(null);
                });
            }}
          >
            预览
          </button>
        </div>
        {mcpPreview !== null && mcpPreview.entries.map((entry, index) => (
          <div key={`${entry.name}-${index}`} className="settings-plugin-market-row">
            <span>{entry.name}</span>
            <span className="dim">{entry.transport?.kind ?? "unknown"}</span>
            {entry.disabled && <span className="settings-badge">禁用</span>}
            {entry.unavailable !== undefined && (
              <span className="settings-badge warn">{entry.unavailable}</span>
            )}
            {entry.conflict === true && <span className="settings-badge warn">冲突</span>}
            {(entry.secrets ?? []).map((secret) => (
              <span key={secret.path.join(".")} className="dim">
                {secret.path.join(".")}:{secret.set ? "已设置" : "空"}
              </span>
            ))}
          </div>
        ))}
      </section>

      <section>
        <h3>插件配置命名空间</h3>
        {(settings.snapshot?.namespaces ?? []).map((view) => {
          const isOpen = expandedNs[view.ns] === true;
          return (
            <div className="settings-plugin" key={view.ns}>
              <button
                type="button"
                className="settings-plugin-head"
                aria-expanded={isOpen}
                onClick={() => setExpandedNs((current) => ({ ...current, [view.ns]: !isOpen }))}
              >
                <span className="settings-plugin-name">{view.ns}</span>
                <span className="settings-plugin-revision">r{view.revision}</span>
              </button>
              {isOpen && (
                <div className="settings-plugin-body">
                  <SettingsNamespaceForm
                    view={view}
                    writable={settings.snapshot?.writable ?? false}
                    busy={settings.busyNs === view.ns}
                    onMutate={settings.mutate}
                  />
                </div>
              )}
            </div>
          );
        })}
      </section>
    </div>
  );
}
