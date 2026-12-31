import { useCallback, useState } from "react";
import {
  pluginRuntimeActivate,
  pluginRuntimeDeactivate,
  pluginRuntimeInventory,
  pluginRuntimeInvoke,
  type PluginRuntimeRow,
} from "../wire/pluginRuntime";

export function PluginRuntimeDebug() {
  const [sessionId, setSessionId] = useState("");
  const [rows, setRows] = useState<PluginRuntimeRow[]>([]);
  const [runId, setRunId] = useState<string | null>(null);
  const [generation, setGeneration] = useState<number | null>(null);
  const [lastValue, setLastValue] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    setError(null);
    const sid = sessionId.trim();
    const result = await pluginRuntimeInventory(sid === "" ? undefined : sid);
    setRows(result.rows);
  }, [sessionId]);

  const activateRow = useCallback(
    async (pluginId: string) => {
      const sid = sessionId.trim();
      if (sid === "") {
        setError("填写 sessionId 后再 activate（用于审计与 session 绑定）。");
        return;
      }
      setBusy(true);
      setError(null);
      try {
        const activated = await pluginRuntimeActivate(sid, pluginId);
        setRunId(activated.runId);
        setGeneration(activated.generation);
        setLastValue(JSON.stringify(activated.surface.invoke.operations));
        await refresh();
      } catch (caught: unknown) {
        setError(caught instanceof Error ? caught.message : String(caught));
      } finally {
        setBusy(false);
      }
    },
    [refresh, sessionId],
  );

  const invokeHello = useCallback(async () => {
    if (runId === null || generation === null) {
      setError("先 activate 一条 installed 包（如 hello-bundle）。");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const invoked = await pluginRuntimeInvoke(runId, generation, "service:hello-bundle", {
        name: "webui",
      });
      setLastValue(JSON.stringify(invoked));
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }, [generation, runId]);

  const deactivateRun = useCallback(async () => {
    if (runId === null) return;
    setBusy(true);
    setError(null);
    try {
      await pluginRuntimeDeactivate(runId);
      setRunId(null);
      setGeneration(null);
      await refresh();
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }, [refresh, runId]);

  return (
    <section>
      <h3>插件运行时（SPR 调试）</h3>
      <p className="dim">
        调用服务端 `pluginRuntime/*`（非官方面 `dynamicCordisRunner`）。生产默认关闭 define。
      </p>
      <div className="settings-plugins-install-row">
        <input
          className="input"
          value={sessionId}
          onChange={(event) => setSessionId(event.target.value)}
          placeholder="sessionId（activate / invoke 必填）"
        />
        <button
          type="button"
          className="btn small"
          disabled={busy}
          onClick={() => {
            void refresh().catch((caught: unknown) => {
              setError(caught instanceof Error ? caught.message : String(caught));
            });
          }}
        >
          刷新 inventory
        </button>
      </div>
      {error !== null && <p className="settings-error">{error}</p>}
      {rows.map((row) => (
        <div key={`${row.pluginId}-${row.kind}`} className="settings-plugin-market-row">
          <span>{row.pluginId}</span>
          <span className="dim">{row.kind}</span>
          <span className="dim">{row.status}</span>
          <button
            type="button"
            className="btn small"
            disabled={busy || row.kind !== "installed"}
            onClick={() => void activateRow(row.pluginId)}
          >
            activate
          </button>
        </div>
      ))}
      {runId !== null && (
        <div className="settings-plugins-install-row">
          <span className="dim">run {runId} gen {generation}</span>
          <button type="button" className="btn small" disabled={busy} onClick={() => void invokeHello()}>
            invoke hello-bundle
          </button>
          <button type="button" className="btn small" disabled={busy} onClick={() => void deactivateRun()}>
            deactivate
          </button>
        </div>
      )}
      {lastValue !== null && (
        <pre className="settings-plugin-preview">{lastValue}</pre>
      )}
    </section>
  );
}