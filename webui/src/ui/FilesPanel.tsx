import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { StreamHandle } from "../wire/mux";
import type {
  WorkspaceChangeFrame,
  WorkspaceFileEntry,
  WorkspaceServices,
} from "../wire/workspace";

const EMPTY_ROOTS: string[] = [];

interface Props {
  sessionId: string | null;
  services: WorkspaceServices;
  /** 工作区环境多目录；空则退回会话相对根 `"."`。 */
  directoryRoots?: string[];
  onOpen: (path: string) => void;
}

function childPath(parent: string, name: string): string {
  if (parent === ".") return name;
  const sep = parent.includes("\\") ? "\\" : "/";
  if (parent.endsWith(sep)) return `${parent}${name}`;
  return `${parent}${sep}${name}`;
}

function rootLabel(path: string): string {
  const normalized = path.replace(/[\\/]+$/, "");
  const parts = normalized.split(/[/\\]/);
  const base = parts[parts.length - 1];
  return base !== "" ? base : path;
}

function entryLabel(entry: WorkspaceFileEntry): string {
  if (entry.type !== "file" || entry.size === undefined) return entry.name;
  const size = entry.size < 1024 ? `${entry.size} B` : `${Math.round(entry.size / 1024)} KB`;
  return `${entry.name} · ${size}`;
}

export function FilesPanel({ sessionId, services, directoryRoots = EMPTY_ROOTS, onOpen }: Props) {
  const topLevels = useMemo(
    () => (directoryRoots.length > 0 ? directoryRoots : ["."]),
    [directoryRoots],
  );
  const [loaded, setLoaded] = useState<Record<string, WorkspaceFileEntry[]>>({});
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set());
  const [loading, setLoading] = useState<ReadonlySet<string>>(() => new Set());
  const [error, setError] = useState<string | null>(null);
  const activeReads = useRef<Set<string>>(new Set());
  const queuedReads = useRef<Set<string>>(new Set());

  useEffect(() => {
    let cancelled = false;
    setLoaded({});
    setExpanded(new Set());
    setLoading(new Set());
    setError(null);
    activeReads.current.clear();
    queuedReads.current.clear();
    if (sessionId === null) return;
    void Promise.all(
      topLevels.map((path) =>
        services.list(sessionId, path).then((result) => ({ path, entries: result.entries })),
      ),
    )
      .then((rows) => {
        if (cancelled) return;
        const next: Record<string, WorkspaceFileEntry[]> = {};
        for (const row of rows) next[row.path] = row.entries;
        setLoaded(next);
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
      });
    return () => {
      cancelled = true;
    };
  }, [services, sessionId, topLevels]);

  const loadDirectory = useCallback(async (path: string) => {
    if (sessionId === null) return;
    if (activeReads.current.has(path)) {
      queuedReads.current.add(path);
      return;
    }
    activeReads.current.add(path);
    setLoading((current) => new Set(current).add(path));
    try {
      for (;;) {
        queuedReads.current.delete(path);
        const result = await services.list(sessionId, path);
        setLoaded((current) => ({ ...current, [path]: result.entries }));
        if (!queuedReads.current.delete(path)) break;
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      activeReads.current.delete(path);
      setLoading((current) => {
        const next = new Set(current);
        next.delete(path);
        return next;
      });
    }
  }, [services, sessionId]);

  const watchKey = [...topLevels, ...expanded].join("\0");

  useEffect(() => {
    if (sessionId === null) return;
    let cancelled = false;
    const handles: StreamHandle[] = [];
    const paths = [...new Set(watchKey.split("\0").filter((path) => path.length > 0))];
    for (const path of paths) {
      let handle: StreamHandle;
      try {
        handle = services.watch(sessionId, path);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : String(cause));
        continue;
      }
      handles.push(handle);
      void (async () => {
        for (;;) {
          const frame = await handle.next();
          if (cancelled) return;
          if (frame.type !== "item") return;
          const value = frame.value as WorkspaceChangeFrame;
          if (value.kind === "change") await loadDirectory(path);
        }
      })().catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
      });
    }
    return () => {
      cancelled = true;
      for (const handle of handles) handle.close();
    };
  }, [services, sessionId, watchKey, loadDirectory]);

  const toggle = (path: string) => {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
    if (!(path in loaded) && !loading.has(path)) void loadDirectory(path);
  };

  const renderEntries = (parent: string, depth: number): ReactNode =>
    (loaded[parent] ?? []).map((entry) => {
      const path = childPath(parent, entry.name);
      const directory = entry.type === "directory";
      const isOpen = expanded.has(path);
      const pending = loading.has(path);
      return (
        <div key={path}>
          <button
            type="button"
            role="treeitem"
            aria-expanded={directory ? isOpen : undefined}
            className={`file-row${directory ? " directory" : ""}`}
            style={{ paddingLeft: `${8 + depth * 14}px` }}
            onClick={() => (directory ? toggle(path) : onOpen(path))}
          >
            <span className="file-mark">
              {directory ? (pending ? "…" : isOpen ? "−" : "+") : "·"}
            </span>
            <span className="file-name">{entryLabel(entry)}</span>
          </button>
          {directory && isOpen && renderEntries(path, depth + 1)}
        </div>
      );
    });

  const anyLoaded = topLevels.some((path) => loaded[path] !== undefined);

  return (
    <div className="panel files-panel">
      <div className="panel-header">
        文件
        <span className="spacer" />
        <span className="dim" style={{ fontSize: 11 }}>{sessionId ?? "未选择会话"}</span>
      </div>
      <div className="panel-body">
        {sessionId === null && <div className="empty">选择会话查看工作区文件</div>}
        {error !== null && <div className="file-error" role="alert">{error}</div>}
        {sessionId !== null && !anyLoaded && error === null && (
          <div className="empty dim">加载中…</div>
        )}
        {sessionId !== null && (
          <div role="tree" aria-label="工作区文件" className="file-tree">
            {topLevels.map((root) => (
              <div key={root} className="file-root-section">
                {topLevels.length > 1 && (
                  <div className="file-root-label dim" style={{ paddingLeft: 8 }}>
                    {rootLabel(root)}
                  </div>
                )}
                {renderEntries(root, topLevels.length > 1 ? 0 : 0)}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}