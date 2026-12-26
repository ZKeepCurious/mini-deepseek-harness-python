import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import {
  ComposerPlainEditor,
  type ComposerEditorHandle,
} from "./lexical/ComposerPlainEditor";
import type { ComposerTokenPayload } from "./lexical/tokenNode";
import type {
  CommandDescriptor,
  ComposerServices,
  PromptMode,
  PromptPart,
  SkillDescriptor,
} from "../wire/composer";
import type { PermissionCatalog, PermissionSelection } from "../wire";
import type { PlanSelection } from "../wire/plan";
import type { ModelCatalog, ModelSelection } from "../wire/session";
import { ModelSelect } from "./ModelSelect";
import {
  detectPermissionArguments,
  detectTrigger,
  fileCandidates,
  formatFileMention,
  formatSessionMention,
  parseSlashLine,
  permissionCandidates,
  replaceRange,
  sessionCandidates,
  slashCandidates,
} from "./triggers";
import type { MenuCandidate, TriggerHit } from "./triggers";
import { usePreferences } from "../app/usePreferences";
import { requiresRiskConfirmation, riskCopyFor } from "../app/permissionPresets";
import { PermissionSelect } from "./PermissionSelect";
import { PlanChip } from "./PlanChip";
import { RiskConfirmation } from "../ui/RiskConfirmation";
import { canResumeQueue } from "../infra/stats";
import { SlotList } from "../slots/SlotList";
import { SlotHoc } from "../slots/SlotHoc";
import type { ComposerFrameSlotContext, ComposerToolbarSlotContext } from "../slots/bootstrap";
import {
  captureSubmissionSnapshot,
  submissionUnchanged,
  type SubmissionSnapshot,
} from "./submissionSnapshot";
import { runWithConcurrencyLimit } from "./fileUploadPool";
import { inboxMessageRpcIds } from "../wire/control";

const COMPOSER_MENU_LISTBOX_ID = "composer-menu-listbox";

function menuOptionDomId(candidateId: string): string {
  return `composer-menu-option-${candidateId.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
}

function triggerHitsEqual(a: TriggerHit, b: TriggerHit): boolean {
  return (
    a.trigger === b.trigger &&
    a.start === b.start &&
    a.end === b.end &&
    a.query === b.query &&
    a.quoted === b.quoted
  );
}

interface Props {
  sessionId: string | null;
  running: boolean;
  services: ComposerServices;
  /** Session `permissions` projection value; null when the capability is absent. */
  permission?: PermissionSelection | null;
  permissionCatalog?: PermissionCatalog | null;
  /** Folded `plan` unit; null when neither the projection nor the log is available. */
  plan?: PlanSelection | null;
  /** Turn plan mode off (`/plan off`). Return a failure string to show on the chip. */
  onExitPlan?: () => Promise<string | null>;
  modelCatalog?: ModelCatalog | null;
  modelSelection?: ModelSelection | null;
  onSelectModel?: (provider: string, model: string) => Promise<string | null>;
  queueLength?: number;
  onResumeQueue?: () => void;
  resumeQueueLabel?: string;
  /** Live `inbox` control projection for this session. */
  inbox?: unknown;
}

interface Selection {
  start: number;
  end: number;
}

interface AttachmentChip {
  key: string;
  name: string;
  receiptId: string | null;
}

interface Catalog {
  commands: CommandDescriptor[];
  skills: SkillDescriptor[];
}

const EMPTY_CATALOG: Catalog = { commands: [], skills: [] };
const DRAFT_PREFIX = "miniharness.draft:";

type ComposerTestWindow = Window & {
  __composerTestFill?: (text: string, selection?: Selection) => void;
  __composerTestWire?: () => string;
};

const VITEST_RUNTIME =
  typeof process !== "undefined" && process.env.VITEST === "true";

function draftKey(sessionId: string): string {
  return `${DRAFT_PREFIX}${sessionId}`;
}

function loadDraft(sessionId: string | null): { text: string; selection: Selection } {
  if (sessionId === null) return { text: "", selection: { start: 0, end: 0 } };
  const raw = localStorage.getItem(draftKey(sessionId));
  if (raw === null) return { text: "", selection: { start: 0, end: 0 } };
  const parsed = JSON.parse(raw) as { text?: unknown; selection?: Partial<Selection> };
  const text = typeof parsed.text === "string" ? parsed.text : "";
  const start = typeof parsed.selection?.start === "number" ? parsed.selection.start : text.length;
  const end = typeof parsed.selection?.end === "number" ? parsed.selection.end : start;
  return { text, selection: { start: Math.min(start, text.length), end: Math.min(end, text.length) } };
}

function saveDraft(sessionId: string | null, text: string, selection: Selection): void {
  if (sessionId === null) return;
  if (text === "") {
    localStorage.removeItem(draftKey(sessionId));
    return;
  }
  localStorage.setItem(draftKey(sessionId), JSON.stringify({ text, selection }));
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function Composer({
  sessionId,
  running,
  services,
  permission = null,
  permissionCatalog = null,
  plan = null,
  onExitPlan,
  modelCatalog = null,
  modelSelection = null,
  onSelectModel,
  queueLength = 0,
  onResumeQueue,
  resumeQueueLabel = "Resume queue",
  inbox,
}: Props) {
  const editorRef = useRef<ComposerEditorHandle | null>(null);
  const draftSeed = useMemo(() => loadDraft(sessionId), [sessionId]);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const savedSelection = useRef<Selection>({ start: 0, end: 0 });
  const catalogCache = useRef<{
    sessionId: string;
    promise: Promise<Catalog>;
  } | null>(null);
  const sessionRef = useRef<string | null>(sessionId);
  sessionRef.current = sessionId;

  const [draft, setDraft] = useState("");
  const [caret, setCaret] = useState(0);
  const [commands, setCommands] = useState<CommandDescriptor[]>([]);
  const [skills, setSkills] = useState<SkillDescriptor[]>([]);
  const [candidates, setCandidates] = useState<MenuCandidate[]>([]);
  const [menuIndex, setMenuIndex] = useState(0);
  const [menuLoading, setMenuLoading] = useState(false);
  const [attachments, setAttachments] = useState<AttachmentChip[]>([]);
  const draftRef = useRef(draft);
  draftRef.current = draft;
  const attachmentsRef = useRef(attachments);
  attachmentsRef.current = attachments;
  const pendingSubmitRef = useRef<{
    requestId: string;
    snap: SubmissionSnapshot;
  } | null>(null);
  const { preferences, update: updatePreferences } = usePreferences();
  const busyMode: PromptMode = preferences.busyEnter === "steer" ? "steer" : "queue";
  const [submitting, setSubmitting] = useState(false);
  const [imeComposing, setImeComposing] = useState(false);
  const [menuDismissed, setMenuDismissed] = useState<TriggerHit | null>(null);
  const [plusSlashAnchor, setPlusSlashAnchor] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [permissionConfirm, setPermissionConfirm] = useState<string | null>(null);
  const [permissionAcknowledged, setPermissionAcknowledged] = useState(false);

  const hit = useMemo(() => detectTrigger(draft, caret), [draft, caret]);
  const plusSlashHit = useMemo((): TriggerHit | null => {
    if (plusSlashAnchor === null) return null;
    const start = Math.max(0, Math.min(plusSlashAnchor, draft.length));
    const end = Math.max(start, Math.min(caret, draft.length));
    return {
      trigger: "/",
      query: draft.slice(start, end),
      quoted: false,
      start,
      end,
    };
  }, [plusSlashAnchor, caret, draft]);
  const insertHit = plusSlashHit ?? hit;
  const menuHit = useMemo(() => {
    const active = plusSlashHit ?? hit;
    if (active === null) return null;
    if (active.trigger !== "/" && active.trigger !== "@") return null;
    if (menuDismissed !== null && triggerHitsEqual(menuDismissed, active)) return null;
    return active;
  }, [hit, menuDismissed, plusSlashHit]);

  useEffect(() => {
    if (menuDismissed === null) return;
    const active = plusSlashHit ?? hit;
    if (active === null || !triggerHitsEqual(menuDismissed, active)) {
      setMenuDismissed(null);
    }
  }, [hit, menuDismissed, plusSlashHit]);

  useEffect(() => {
    if (hit?.trigger === "/") setPlusSlashAnchor(null);
  }, [hit]);
  const permissionHit = useMemo(
    () =>
      sessionId === null || permissionCatalog === null
        ? null
        : detectPermissionArguments(draft, caret),
    [caret, draft, permissionCatalog, sessionId],
  );

  const loadCatalogs = useCallback(async (): Promise<Catalog> => {
    if (sessionId === null) return EMPTY_CATALOG;
    const cached = catalogCache.current;
    if (cached !== null && cached.sessionId === sessionId) return cached.promise;
    const promise = (async () => {
      try {
        const [nextCommands, nextSkills] = await Promise.all([
          services.listCommands(sessionId),
          services.listSkills(sessionId),
        ]);
        if (sessionRef.current === sessionId) {
          setCommands(nextCommands);
          setSkills(nextSkills);
        }
        return { commands: nextCommands, skills: nextSkills };
      } catch (cause) {
        if (sessionRef.current === sessionId) {
          catalogCache.current = null;
          setError(errorMessage(cause));
        }
        return EMPTY_CATALOG;
      }
    })();
    catalogCache.current = { sessionId, promise };
    return promise;
  }, [services, sessionId]);

  useEffect(() => {
    const restored = loadDraft(sessionId);
    setDraft(restored.text);
    setCaret(restored.selection.end);
    savedSelection.current = restored.selection;
    setCommands([]);
    setSkills([]);
    setCandidates([]);
    setMenuLoading(false);
    setAttachments([]);
    setError(null);
    setPermissionAcknowledged(false);
    setPermissionConfirm(null);
    catalogCache.current = null;
    if (sessionId !== null) void loadCatalogs();
  }, [loadCatalogs, sessionId]);

  useEffect(() => {
    saveDraft(sessionId, draft, savedSelection.current);
  }, [caret, draft, sessionId]);

  useEffect(() => {
    if (!VITEST_RUNTIME) return;
    let cancelled = false;
    const arm = (): void => {
      if (cancelled) return;
      const handle = editorRef.current;
      if (handle === null) {
        requestAnimationFrame(arm);
        return;
      }
      (window as ComposerTestWindow).__composerTestFill = (text, selection) => {
        const end = selection?.end ?? text.length;
        const start = selection?.start ?? end;
        handle.setPlainText(text, { start, end });
      };
      (window as ComposerTestWindow).__composerTestWire = () => handle.getPlainText();
    };
    arm();
    return () => {
      cancelled = true;
      delete (window as ComposerTestWindow).__composerTestFill;
      delete (window as ComposerTestWindow).__composerTestWire;
    };
  }, [sessionId]);

  useEffect(() => {
    if (menuHit === null || menuHit.trigger !== "/" || sessionId === null || permissionHit !== null) {
      return;
    }
    setCandidates(slashCandidates(commands, skills, menuHit.query));
    setMenuIndex(0);
  }, [commands, menuHit, permissionHit, sessionId, skills]);

  useEffect(() => {
    if (permissionHit === null) return;
    // A complete preset value is the argued command path: the line already
    // names its target, so Enter must run it as typed instead of accepting a
    // menu row (the risk gate belongs to the pickers, not the typed command).
    if (permissionCatalog?.options.some((option) => option.value === permissionHit.query) === true) {
      setCandidates([]);
      setMenuLoading(false);
      return;
    }
    const next = permissionCandidates(
      permissionCatalog?.options ?? [],
      permission?.currentValue ?? null,
      permissionHit.query,
    );
    setCandidates(next);
    setMenuIndex(Math.max(0, next.findIndex((candidate) => candidate.active === true)));
    setMenuLoading(false);
  }, [permission, permissionCatalog, permissionHit]);

  useEffect(() => {
    if (menuHit === null || menuHit.trigger !== "@" || sessionId === null) {
      if (menuHit?.trigger !== "@") setMenuLoading(false);
      return;
    }
    let cancelled = false;
    setMenuLoading(true);
    const timer = setTimeout(() => {
      void (async () => {
        try {
          const [files, sessions] = await Promise.all([
            services.listFileReferences(sessionId, menuHit.query),
            services.listSessionReferences(sessionId, menuHit.query),
          ]);
          if (cancelled) return;
          setCandidates([
            ...fileCandidates(files, menuHit.query),
            ...sessionCandidates(
              sessions.filter((candidate) => candidate.sessionId !== sessionId),
              menuHit.query,
            ),
          ]);
          setMenuIndex(0);
          setMenuLoading(false);
        } catch (cause) {
          if (cancelled) return;
          setCandidates([]);
          setMenuLoading(false);
          setError(errorMessage(cause));
        }
      })();
    }, 80);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [menuHit, services, sessionId]);

  useEffect(() => {
    if (menuHit?.trigger !== "@" && menuHit?.trigger !== "/" && permissionHit === null) {
      setCandidates([]);
      setMenuLoading(false);
    }
  }, [menuHit, permissionHit]);

  useEffect(() => {
    const el = menuRef.current?.querySelector('[aria-selected="true"]');
    if (el !== null && el !== undefined && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ block: "nearest" });
    }
  }, [candidates, menuIndex]);

  const menuOpen = permissionHit !== null
    ? candidates.length > 0
    : menuHit !== null && (menuLoading || candidates.length > 0);
  const activeIndex = Math.min(menuIndex, Math.max(0, candidates.length - 1));
  const activeMenuOptionId =
    menuOpen && candidates[activeIndex] !== undefined
      ? menuOptionDomId(candidates[activeIndex].id)
      : undefined;

  const focusComposer = () => {
    const handle = editorRef.current;
    if (handle === null) return;
    const selection = savedSelection.current;
    handle.setPlainText(draft, {
      start: Math.min(selection.start, draft.length),
      end: Math.min(selection.end, draft.length),
    });
    handle.focus();
  };

  const onEditorTextChange = (text: string, caret: number, selection: Selection) => {
    savedSelection.current = selection;
    setDraft(text);
    setCaret(caret);
    saveDraft(sessionId, text, selection);
    if (!VITEST_RUNTIME) {
      const handle = editorRef.current;
      if (handle !== null) {
        const schedule =
          typeof requestAnimationFrame === "function"
            ? requestAnimationFrame
            : (callback: FrameRequestCallback) => setTimeout(() => callback(Date.now()), 0);
        schedule(() => handle.scrollCaretIntoView());
      }
    }
  };

  const applyInsertion = (insertion: string, token?: ComposerTokenPayload) => {
    if (insertHit === null) return;
    const wire = token?.wire ?? insertion;
    const next = replaceRange(draft, insertHit.start, insertHit.end, wire);
    setDraft(next.text);
    setCaret(next.caret);
    savedSelection.current = { start: next.caret, end: next.caret };
    const el = editorRef.current;
    if (el !== null) {
      const selection = { start: next.caret, end: next.caret };
      if (token !== undefined) {
        el.replaceTextRange(insertHit.start, insertHit.end, wire, token);
      } else {
        el.setPlainText(next.text, selection);
      }
      el.scrollCaretIntoView();
    }
  };

  const pick = (candidate: MenuCandidate) => {
    if (candidate.kind === "permission") {
      if (requiresRiskConfirmation(candidate.value)) {
        setCandidates([]);
        setMenuLoading(false);
        setPermissionAcknowledged(false);
        setPermissionConfirm(candidate.value);
        return;
      }
      void executePermission(candidate.value);
      return;
    }
    setPlusSlashAnchor(null);
    if (candidate.kind === "command" || candidate.kind === "skill") {
      const wire = `/${candidate.value} `;
      applyInsertion(wire, {
        kind: candidate.kind,
        wire,
        label: `/${candidate.value}`,
      });
      return;
    }
    if (candidate.kind === "file" || candidate.kind === "directory") {
      const mention = formatFileMention(
        { path: candidate.value, kind: candidate.kind },
        insertHit?.quoted ?? false,
      );
      if (mention === undefined) {
        setError(`路径无法安全引用：${candidate.value}`);
        return;
      }
      const wire = candidate.kind === "directory" ? mention : `${mention} `;
      applyInsertion(wire, {
        kind: candidate.kind,
        wire,
        label: candidate.label,
      });
      return;
    }
    const mention =
      candidate.mention ??
      formatSessionMention({
        sessionId: candidate.value,
        label: candidate.label,
        displayTitle: candidate.label,
      });
    const wire = `${mention} `;
    applyInsertion(wire, {
      kind: "session",
      wire,
      label: candidate.label,
    });
  };

  const clearDraft = () => {
    setDraft("");
    setCaret(0);
    savedSelection.current = { start: 0, end: 0 };
    saveDraft(sessionId, "", { start: 0, end: 0 });
    setAttachments([]);
    setCandidates([]);
    setMenuIndex(0);
    editorRef.current?.setPlainText("", { start: 0, end: 0 });
  };

  const clearDraftIfSnapshot = (snap: SubmissionSnapshot): boolean => {
    if (
      !submissionUnchanged(snap, draftRef.current, attachmentsRef.current)
    ) {
      return false;
    }
    clearDraft();
    return true;
  };

  useEffect(() => {
    const pending = pendingSubmitRef.current;
    if (pending === null || inbox === undefined) return;
    if (!inboxMessageRpcIds(inbox).has(pending.requestId)) return;
    if (clearDraftIfSnapshot(pending.snap)) {
      pendingSubmitRef.current = null;
    }
  }, [inbox]);

  /** Run one `/permission <preset>` switch through the session command path. */
  const executePermission = async (value: string): Promise<void> => {
    if (sessionId === null) return;
    setError(null);
    try {
      const execution = await services.executeCommand(sessionId, `/permission ${value}`, []);
      if (execution === null) return;
      if (execution.result.kind === "error") {
        setError(execution.result.text ?? "命令执行失败");
      }
      clearDraft();
    } catch (cause) {
      setError(errorMessage(cause));
    }
  };

  const permissionRisk =
    permissionConfirm === null ? null : riskCopyFor(permissionConfirm, "session");

  const submit = async () => {
    if (sessionId === null || submitting || imeComposing || pendingSubmitRef.current !== null) {
      return;
    }
    const text = draft.trim();
    if (text === "" && attachments.length === 0) return;
    if (attachments.some((attachment) => attachment.receiptId === null)) return;
    const submissionSnap = captureSubmissionSnapshot(text, attachments);
    setError(null);
    setSubmitting(true);
    let promptRequestId: string | null = null;
    try {
      const catalog = text.startsWith("/") ? await loadCatalogs() : EMPTY_CATALOG;
      const files: PromptPart[] = attachments.map((attachment) => ({
        type: "file",
        receiptId: attachment.receiptId!,
      }));
      const content: PromptPart[] = [
        ...(text === "" ? [] : [{ type: "text" as const, text }]),
        ...files,
      ];
      const mode: PromptMode = running ? busyMode : "queue";
      if (text.startsWith("/")) {
        const parsed = parseSlashLine(text);
        if (parsed !== null) {
          const command = catalog.commands.find((item) => item.name === parsed.name);
          const skill = catalog.skills.find((item) => item.name === parsed.name);
          if (command !== undefined && skill === undefined) {
            const execution = await services.executeCommand(sessionId, text, files);
            if (execution !== null) {
              if (execution.result.kind === "error") {
                setError(execution.result.text ?? "命令执行失败");
                return;
              }
              clearDraftIfSnapshot(submissionSnap);
              return;
            }
          } else if (skill !== undefined && command === undefined) {
            promptRequestId = crypto.randomUUID();
            pendingSubmitRef.current = { requestId: promptRequestId, snap: submissionSnap };
            await services.sendPrompt(sessionId, content, mode, {
              requestId: promptRequestId,
            });
            clearDraftIfSnapshot(submissionSnap);
            return;
          }
        }
      }
      promptRequestId = crypto.randomUUID();
      pendingSubmitRef.current = { requestId: promptRequestId, snap: submissionSnap };
      await services.sendPrompt(sessionId, content, mode, { requestId: promptRequestId });
      clearDraftIfSnapshot(submissionSnap);
    } catch (cause) {
      pendingSubmitRef.current = null;
      setError(errorMessage(cause));
    } finally {
      if (
        promptRequestId !== null &&
        pendingSubmitRef.current?.requestId === promptRequestId
      ) {
        pendingSubmitRef.current = null;
      }
      setSubmitting(false);
    }
  };

  const upload = async (files: FileList) => {
    if (sessionId === null) return;
    setError(null);
    const list = Array.from(files);
    const staged = list.map((file) => ({
      file,
      key: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
      name: file.name,
    }));
    setAttachments((current) => [
      ...current,
      ...staged.map((item) => ({ key: item.key, name: item.name, receiptId: null })),
    ]);
    const uploadSessionId = sessionId;
    await runWithConcurrencyLimit(
      staged,
      preferences.maxConcurrentFileUploads,
      async (item) => {
        try {
          const uploaded = await services.uploadFile(uploadSessionId, item.file);
          setAttachments((current) =>
            current.map((attachment) =>
              attachment.key === item.key
                ? { ...attachment, receiptId: uploaded.receiptId }
                : attachment,
            ),
          );
        } catch (cause) {
          setAttachments((current) => current.filter((attachment) => attachment.key !== item.key));
          setError(errorMessage(cause));
        }
      },
    );
  };

  const disabled = sessionId === null;
  const composerFrameContext = useMemo(
    (): ComposerFrameSlotContext => ({ sessionId, disabled }),
    [sessionId, disabled],
  );
  const editorLocked = disabled || submitting;
  const placeholder = disabled
    ? "先选择或新建会话"
    : running && busyMode === "steer"
      ? "输入插话，Enter 立即发送…"
      : "Message or run a task, / commands, @ files or sessions";

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return;
    if (menuOpen) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        setMenuIndex((current) => (current + 1) % Math.max(1, candidates.length));
        return;
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        setMenuIndex((current) =>
          (current - 1 + Math.max(1, candidates.length)) % Math.max(1, candidates.length),
        );
        return;
      }
      if (event.key === "Tab" && event.shiftKey) {
        event.preventDefault();
        const active = plusSlashHit ?? hit;
        if (active !== null) setMenuDismissed(active);
        setPlusSlashAnchor(null);
        setCandidates([]);
        setMenuLoading(false);
        return;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        const candidate = candidates[activeIndex];
        if (candidate !== undefined) {
          event.preventDefault();
          pick(candidate);
          return;
        }
      }
      if (event.key === "Escape") {
        event.preventDefault();
        const active = plusSlashHit ?? hit;
        if (active !== null) setMenuDismissed(active);
        setPlusSlashAnchor(null);
        setCandidates([]);
        setMenuLoading(false);
        return;
      }
    }
    if (
      event.key === "+" &&
      !event.shiftKey &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.altKey &&
      !disabled
    ) {
      event.preventDefault();
      setPlusSlashAnchor(caret);
      setMenuDismissed(null);
      setCandidates(slashCandidates(commands, skills, ""));
      setMenuIndex(0);
      if (sessionId !== null) void loadCatalogs();
      return;
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  };

  return (
    <div
      className="composer"
      onMouseDown={(event) => {
        const target = event.target as Element;
        if (target.closest("button, input, textarea, a, label, .composer-menu, .composer-input") !== null) {
          return;
        }
        event.preventDefault();
        focusComposer();
      }}
    >
      {menuOpen && (
        <div
          className="composer-menu"
          id={COMPOSER_MENU_LISTBOX_ID}
          role="listbox"
          aria-label={permissionHit !== null ? "/permission 匹配项" : "Trigger suggestions"}
          ref={menuRef}
        >
          {menuLoading && candidates.length === 0 && (
            <div className="composer-menu-status" role="status">
              加载候选中…
            </div>
          )}
          {candidates.map((candidate, index) => {
            const first = index === 0 || candidates[index - 1].group !== candidate.group;
            const selected = index === activeIndex;
            return (
              <div key={candidate.id}>
                {first && <div className="composer-menu-group">{candidate.group}</div>}
                <button
                  type="button"
                  id={menuOptionDomId(candidate.id)}
                  role="option"
                  aria-selected={selected}
                  aria-current={candidate.active === true ? "true" : undefined}
                  className={`composer-menu-row${selected ? " active" : ""}${candidate.active === true ? " current" : ""}`}
                  onMouseDown={(event) => event.preventDefault()}
                  onMouseEnter={() => setMenuIndex(index)}
                  onClick={() => pick(candidate)}
                >
                  <span className="composer-menu-label">{candidate.label}</span>
                  {candidate.badge !== undefined && (
                    <span className="composer-menu-badge">{candidate.badge}</span>
                  )}
                  {candidate.detail !== undefined && (
                    <span className="composer-menu-detail">{candidate.detail}</span>
                  )}
                </button>
              </div>
            );
          })}
        </div>
      )}

      <SlotHoc name="conversation.composer.frame" context={composerFrameContext}>
        <div className="composer-card">
        {attachments.length > 0 && (
          <div className="composer-attachments">
            {attachments.map((attachment) => (
              <span
                className={`composer-attachment${attachment.receiptId === null ? " pending" : ""}`}
                key={attachment.key}
              >
                <span>{attachment.name}</span>
                {attachment.receiptId === null && <span className="dim">上传中</span>}
                <button
                  type="button"
                  aria-label={`移除 ${attachment.name}`}
                  onClick={() =>
                    setAttachments((current) =>
                      current.filter((item) => item.key !== attachment.key),
                    )
                  }
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
        {error !== null && (
          <div className="composer-error" role="alert">
            {error}
          </div>
        )}
        <ComposerPlainEditor
          ref={editorRef}
          sessionKey={sessionId ?? "none"}
          disabled={editorLocked}
          placeholder={placeholder}
          ariaLabel="Message or run a task, / commands, @ files or sessions"
          initialText={draftSeed.text}
          initialSelection={draftSeed.selection}
          onTextChange={onEditorTextChange}
          onKeyDown={onKeyDown}
          onBlur={() => saveDraft(sessionId, draft, savedSelection.current)}
          onComposingChange={setImeComposing}
          ariaBusy={submitting}
          ariaExpanded={menuOpen}
          ariaControls={menuOpen ? COMPOSER_MENU_LISTBOX_ID : undefined}
          ariaActiveDescendant={activeMenuOptionId}
          onFocus={() => {
            const length = draft.length;
            if (
              length > 0 &&
              savedSelection.current.start === 0 &&
              savedSelection.current.end === 0
            ) {
              savedSelection.current = { start: length, end: length };
            }
            editorRef.current?.setPlainText(draft, {
              start: Math.min(savedSelection.current.start, length),
              end: Math.min(savedSelection.current.end, length),
            });
          }}
          style={{ maxHeight: "calc(14 * 1.5em + 20px)", overflowY: "auto" }}
        />
        <div className="composer-toolbar">
          {onSelectModel !== undefined && (
            <ModelSelect
              catalog={modelCatalog}
              selection={modelSelection}
              locked={disabled}
              onSelect={onSelectModel}
            />
          )}
          <PermissionSelect
            selection={permission}
            catalog={permissionCatalog}
            locked={disabled}
            onSelect={executePermission}
          />
          {onExitPlan !== undefined && (
            <PlanChip plan={plan} locked={disabled} onExit={onExitPlan} />
          )}
          <input
            ref={fileInputRef}
            type="file"
            multiple
            hidden
            onChange={(event) => {
              const files = event.currentTarget.files;
              event.currentTarget.value = "";
              if (files !== null) void upload(files);
            }}
          />
          <SlotList<ComposerToolbarSlotContext>
            name="conversation.composer.toolbar"
            className="composer-toolbar-slots"
            context={{
              disabled,
              openFilePicker: () => fileInputRef.current?.click(),
            }}
          />
          <span className="spacer" />
          {!running &&
            onResumeQueue !== undefined &&
            canResumeQueue({
              running,
              draftEmpty: draft.trim() === "" && attachments.length === 0,
              queueLength,
            }) && (
            <button type="button" className="btn small" onClick={onResumeQueue}>
              {resumeQueueLabel}
            </button>
          )}
          {running && (
            <div className="composer-mode" role="group" aria-label="Busy Enter mode">
              <button
                type="button"
                className={`btn small${busyMode === "queue" ? "" : " ghost"}`}
                onClick={() => updatePreferences({ busyEnter: "queue" })}
              >
                排队
              </button>
              <button
                type="button"
                className={`btn small${busyMode === "steer" ? "" : " ghost"}`}
                onClick={() => updatePreferences({ busyEnter: "steer" })}
              >
                插话
              </button>
            </div>
          )}
          <button
            type="button"
            className="btn"
            disabled={
              disabled ||
              submitting ||
              imeComposing ||
              attachments.some((attachment) => attachment.receiptId === null) ||
              (draft.trim() === "" && attachments.length === 0)
            }
            onClick={() => void submit()}
          >
            {submitting
              ? "发送中…"
              : running
                ? busyMode === "steer"
                  ? "插话"
                  : "排队"
                : "发送"}
          </button>
        </div>
        </div>
      </SlotHoc>

      {permissionConfirm !== null && permissionRisk !== null && (
        <RiskConfirmation
          open
          title={permissionRisk.title}
          description={permissionRisk.description}
          acknowledgeLabel={permissionRisk.acknowledgeLabel}
          cancelLabel={permissionRisk.cancelLabel}
          closeLabel="关闭"
          confirmLabel={permissionRisk.confirmLabel}
          acknowledged={permissionAcknowledged}
          disabled={disabled}
          onAcknowledgedChange={setPermissionAcknowledged}
          onCancel={() => {
            setPermissionAcknowledged(false);
            setPermissionConfirm(null);
            focusComposer();
          }}
          onConfirm={() => {
            const value = permissionConfirm;
            setPermissionAcknowledged(false);
            setPermissionConfirm(null);
            void executePermission(value);
          }}
        />
      )}
    </div>
  );
}
