import { useEffect } from "react";
import { useLexicalComposerContext } from "@lexical/react/LexicalComposerContext";
import type { LexicalNode } from "lexical";
import {
  $createNodeSelection,
  $getSelection,
  $isNodeSelection,
  $isRangeSelection,
  $isTextNode,
  $setSelection,
  COMMAND_PRIORITY_CRITICAL,
  KEY_BACKSPACE_COMMAND,
  KEY_DELETE_COMMAND,
} from "lexical";
import { $isComposerTokenNode, ComposerTokenNode, type ComposerTokenKind } from "./tokenNode";

const COMMAND_LIKE: ReadonlySet<ComposerTokenKind> = new Set(["command", "skill"]);

function isCommandLike(node: ComposerTokenNode): boolean {
  return COMMAND_LIKE.has(node.getKind());
}

function tokenBeforeCaret(): ComposerTokenNode | null {
  const selection = $getSelection();
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null;
  const anchor = selection.anchor;
  let node: LexicalNode = anchor.getNode();
  if ($isTextNode(node) && anchor.offset === 0) {
    const previous = node.getPreviousSibling();
    if ($isComposerTokenNode(previous) && isCommandLike(previous)) return previous;
    return null;
  }
  if ($isComposerTokenNode(node) && isCommandLike(node)) {
    return node;
  }
  return null;
}

function tokenAfterCaret(): ComposerTokenNode | null {
  const selection = $getSelection();
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null;
  const anchor = selection.anchor;
  const node = anchor.getNode();
  if ($isTextNode(node) && anchor.offset >= node.getTextContentSize()) {
    const next = node.getNextSibling();
    if ($isComposerTokenNode(next) && isCommandLike(next)) return next;
  }
  if ($isComposerTokenNode(node) && isCommandLike(node)) {
    return node;
  }
  return null;
}

function selectToken(node: ComposerTokenNode): void {
  const nodeSelection = $createNodeSelection();
  nodeSelection.add(node.getKey());
  $setSelection(nodeSelection);
}

export function registerComposerTokenKeyboard(editor: import("lexical").LexicalEditor): () => void {
  const unregisterBackspace = editor.registerCommand(
      KEY_BACKSPACE_COMMAND,
      (event) => {
        const selection = $getSelection();
        if ($isNodeSelection(selection)) {
          const nodes = selection.getNodes();
          if (
            nodes.length === 1 &&
            $isComposerTokenNode(nodes[0]) &&
            isCommandLike(nodes[0])
          ) {
            nodes[0].remove();
            event?.preventDefault();
            return true;
          }
          return false;
        }
        const token = tokenBeforeCaret();
        if (token !== null) {
          selectToken(token);
          event?.preventDefault();
          return true;
        }
        return false;
      },
      COMMAND_PRIORITY_CRITICAL,
    );
    const unregisterDelete = editor.registerCommand(
      KEY_DELETE_COMMAND,
      (event) => {
        const selection = $getSelection();
        if ($isNodeSelection(selection)) return false;
        const token = tokenAfterCaret();
        if (token !== null) {
          selectToken(token);
          event?.preventDefault();
          return true;
        }
        return false;
      },
      COMMAND_PRIORITY_CRITICAL,
    );
  return () => {
    unregisterBackspace();
    unregisterDelete();
  };
}

export function ComposerTokenKeyboardPlugin(): null {
  const [editor] = useLexicalComposerContext();

  useEffect(() => registerComposerTokenKeyboard(editor), [editor]);

  return null;
}