import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MutableRefObject,
} from "react";
import { LexicalComposer } from "@lexical/react/LexicalComposer";
import { RichTextPlugin } from "@lexical/react/LexicalRichTextPlugin";
import { ContentEditable } from "@lexical/react/LexicalContentEditable";
import { HistoryPlugin } from "@lexical/react/LexicalHistoryPlugin";
import { OnChangePlugin } from "@lexical/react/LexicalOnChangePlugin";
import { LexicalErrorBoundary } from "@lexical/react/LexicalErrorBoundary";
import { useLexicalComposerContext } from "@lexical/react/LexicalComposerContext";
import type { EditorState, LexicalEditor } from "lexical";
import {
  $readPlainTextState,
  $writePlainTextContent,
  readPlainTextState,
  replaceEditorRange,
  writePlainTextContent,
  type PlainSelection,
} from "./plainText";
import { ComposerTokenKeyboardPlugin } from "./composerTokenKeyboard";
import { ComposerTokenNode } from "./tokenNode";

export interface ComposerEditorHandle {
  focus(): void;
  getPlainText(): string;
  setPlainText(text: string, selection: PlainSelection): void;
  replaceTextRange(
    start: number,
    end: number,
    wire: string,
    token?: import("./tokenNode").ComposerTokenPayload,
  ): void;
  scrollCaretIntoView(): void;
}

const COMPOSER_NAMESPACE = "miniharness-composer";
const VITEST_RUNTIME =
  typeof process !== "undefined" && process.env.VITEST === "true";

const theme = {
  paragraph: "composer-lexical-paragraph",
};

function InitialTextPlugin({
  text,
  selection,
}: {
  text: string;
  selection: PlainSelection;
}): null {
  const [editor] = useLexicalComposerContext();
  const seeded = useRef(false);
  useEffect(() => {
    if (seeded.current) return;
    seeded.current = true;
    editor.update(() => {
      $writePlainTextContent(text, selection);
    });
  }, [editor, selection.end, selection.start, text]);
  return null;
}

function EditorBridgePlugin({
  bridgeRef,
}: {
  bridgeRef: MutableRefObject<LexicalEditor | null>;
}): null {
  const [editor] = useLexicalComposerContext();
  useEffect(() => {
    bridgeRef.current = editor;
    return () => {
      bridgeRef.current = null;
    };
  }, [bridgeRef, editor]);
  return null;
}

interface Props {
  sessionKey: string;
  disabled: boolean;
  placeholder: string;
  ariaLabel: string;
  initialText: string;
  initialSelection: PlainSelection;
  onTextChange: (text: string, caret: number, selection: PlainSelection) => void;
  onKeyDown: (event: ReactKeyboardEvent<HTMLDivElement>) => void;
  onBlur: () => void;
  onFocus: () => void;
  onComposingChange?: (composing: boolean) => void;
  ariaControls?: string;
  ariaActiveDescendant?: string;
  ariaExpanded?: boolean;
  ariaBusy?: boolean;
  style?: React.CSSProperties;
}

export const ComposerPlainEditor = forwardRef<ComposerEditorHandle, Props>(function ComposerPlainEditor(
  {
    sessionKey,
    disabled,
    placeholder,
    ariaLabel,
    initialText,
    initialSelection,
    onTextChange,
    onKeyDown,
    onBlur,
    onFocus,
    onComposingChange,
    ariaControls,
    ariaActiveDescendant,
    ariaExpanded,
    ariaBusy,
    style,
  },
  ref,
) {
  const editorRef = useRef<LexicalEditor | null>(null);
  const editableRef = useRef<HTMLDivElement | null>(null);
  const [composing, setComposing] = useState(false);

  const scrollCaretIntoView = () => {
    try {
      const root = editableRef.current;
      if (root === null) return;
      const selection = window.getSelection();
      if (selection === null || selection.rangeCount === 0) {
        root.scrollTop = root.scrollHeight;
        return;
      }
      const range = selection.getRangeAt(0);
      if (typeof range.getBoundingClientRect !== "function") {
        root.scrollTop = root.scrollHeight;
        return;
      }
      const rect = range.getBoundingClientRect();
      if (rect.height === 0 && rect.width === 0) {
        root.scrollTop = root.scrollHeight;
        return;
      }
      if (typeof root.getBoundingClientRect !== "function") {
        root.scrollTop = root.scrollHeight;
        return;
      }
      const box = root.getBoundingClientRect();
      if (rect.top < box.top) {
        root.scrollTop -= box.top - rect.top;
      } else if (rect.bottom > box.bottom) {
        root.scrollTop += rect.bottom - box.bottom;
      }
    } catch {
      const root = editableRef.current;
      if (root !== null) root.scrollTop = root.scrollHeight;
    }
  };

  useImperativeHandle(ref, () => ({
    focus() {
      const editor = editorRef.current;
      if (editor === null) return;
      editor.focus();
    },
    getPlainText() {
      const editor = editorRef.current;
      if (editor === null) return "";
      return readPlainTextState(editor).text;
    },
    setPlainText(text: string, selection: PlainSelection) {
      const editor = editorRef.current;
      if (editor === null) return;
      writePlainTextContent(editor, text, selection);
      if (!VITEST_RUNTIME) {
        queueMicrotask(() => {
          editor.focus();
        });
      }
    },
    replaceTextRange(start, end, wire, token) {
      const editor = editorRef.current;
      if (editor === null) return;
      replaceEditorRange(editor, start, end, wire, token);
      if (!VITEST_RUNTIME) {
        queueMicrotask(() => {
          editor.focus();
        });
      }
    },
    scrollCaretIntoView,
  }));

  const handleChange = (editorState: EditorState) => {
    editorState.read(() => {
      const { text, selection } = $readPlainTextState();
      onTextChange(text, selection.end, selection);
    });
  };

  return (
    <LexicalComposer
      key={sessionKey}
      initialConfig={{
        namespace: COMPOSER_NAMESPACE,
        theme,
        nodes: [ComposerTokenNode],
        onError(error) {
          throw error;
        },
        editable: !disabled,
      }}
    >
      <div className="composer-input-wrap">
        <RichTextPlugin
          contentEditable={
            <ContentEditable
              ref={editableRef}
              className="composer-input"
              aria-label={ariaLabel}
              aria-multiline="true"
              role="textbox"
              aria-haspopup={ariaControls === undefined ? undefined : "listbox"}
              aria-expanded={ariaExpanded}
              aria-controls={ariaControls}
              aria-activedescendant={ariaActiveDescendant}
              aria-busy={ariaBusy === true ? true : undefined}
              style={style}
              onKeyDown={onKeyDown}
              onBlur={onBlur}
              onFocus={onFocus}
              onCompositionStart={() => {
                setComposing(true);
                onComposingChange?.(true);
              }}
              onCompositionEnd={() => {
                setComposing(false);
                onComposingChange?.(false);
              }}
            />
          }
          placeholder={
            composing ? null : (
              <div className="composer-placeholder" aria-hidden="true">
                {placeholder}
              </div>
            )
          }
          ErrorBoundary={LexicalErrorBoundary}
        />
        <HistoryPlugin />
        <OnChangePlugin onChange={handleChange} />
        <ComposerTokenKeyboardPlugin />
        <EditablePlugin disabled={disabled} />
        <InitialTextPlugin text={initialText} selection={initialSelection} />
        <EditorBridgePlugin bridgeRef={editorRef} />
      </div>
    </LexicalComposer>
  );
});

function EditablePlugin({ disabled }: { disabled: boolean }): null {
  const [editor] = useLexicalComposerContext();
  useEffect(() => {
    editor.setEditable(!disabled);
  }, [disabled, editor]);
  return null;
}