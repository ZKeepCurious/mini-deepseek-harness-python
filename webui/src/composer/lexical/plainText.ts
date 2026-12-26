import type { LexicalEditor, LexicalNode, PointType, RangeSelection } from "lexical";
import {
  $createParagraphNode,
  $createRangeSelection,
  $createTextNode,
  $getRoot,
  $getSelection,
  $insertNodes,
  $isElementNode,
  $isParagraphNode,
  $isRangeSelection,
  $isTextNode,
  $setSelection,
} from "lexical";
import {
  $createComposerTokenNode,
  $isComposerTokenNode,
  type ComposerTokenPayload,
} from "./tokenNode";

export interface PlainSelection {
  start: number;
  end: number;
}

function $offsetForPoint(root: ReturnType<typeof $getRoot>, point: PointType): number {
  let offset = 0;
  let found = false;

  const visit = (node: LexicalNode): void => {
    if (found) return;
    if ($isTextNode(node) || $isComposerTokenNode(node)) {
      const key = node.getKey();
      if (key === point.key) {
        offset += point.offset;
        found = true;
        return;
      }
      offset += node.getTextContentSize();
      return;
    }
    if ($isElementNode(node)) {
      const children = node.getChildren();
      for (let index = 0; index < children.length; index += 1) {
        visit(children[index]);
        if (found) return;
      }
      if ($isParagraphNode(node) && node.getNextSibling() !== null && !found) {
        offset += 1;
      }
    }
  };

  for (const child of root.getChildren()) {
    visit(child);
    if (found) break;
    if ($isParagraphNode(child) && child.getNextSibling() !== null && !found) {
      offset += 1;
    }
  }
  return offset;
}

export function $readPlainTextState(): { text: string; selection: PlainSelection } {
  const root = $getRoot();
  const text = root.getTextContent();
  const raw = $getSelection();
  if (!$isRangeSelection(raw)) {
    const end = text.length;
    return { text, selection: { start: end, end } };
  }
  const anchor = $offsetForPoint(root, raw.anchor);
  const focus = $offsetForPoint(root, raw.focus);
  return {
    text,
    selection: { start: Math.min(anchor, focus), end: Math.max(anchor, focus) },
  };
}

function $pointAtOffset(
  root: ReturnType<typeof $getRoot>,
  target: number,
): { key: string; offset: number } | null {
  let offset = 0;

  const visit = (node: LexicalNode): { key: string; offset: number } | null => {
    if ($isTextNode(node) || $isComposerTokenNode(node)) {
      const size = node.getTextContentSize();
      if (target <= offset + size) {
        return { key: node.getKey(), offset: Math.max(0, target - offset) };
      }
      offset += size;
      return null;
    }
    if ($isElementNode(node)) {
      for (const child of node.getChildren()) {
        const hit = visit(child);
        if (hit !== null) return hit;
      }
      if ($isParagraphNode(node) && node.getNextSibling() !== null) {
        if (target === offset) {
          const next = node.getNextSibling();
          if (next !== null && $isElementNode(next)) {
            const first = next.getFirstChild();
            if (first !== null && $isTextNode(first)) {
              return { key: first.getKey(), offset: 0 };
            }
          }
        }
        offset += 1;
      }
    }
    return null;
  };

  for (const child of root.getChildren()) {
    const hit = visit(child);
    if (hit !== null) return hit;
    if ($isParagraphNode(child) && child.getNextSibling() !== null) {
      if (target === offset) {
        const next = child.getNextSibling();
        if (next !== null && $isElementNode(next)) {
          const first = next.getFirstChild();
          if (first !== null && $isTextNode(first)) {
            return { key: first.getKey(), offset: 0 };
          }
        }
      }
      offset += 1;
    }
  }
  return null;
}

function $applyRangeSelection(root: ReturnType<typeof $getRoot>, selection: PlainSelection): void {
  const startPoint = $pointAtOffset(root, selection.start);
  const endPoint = $pointAtOffset(root, selection.end);
  if (startPoint === null || endPoint === null) return;
  const next = $createRangeSelection();
  next.anchor.set(startPoint.key, startPoint.offset, "text");
  next.focus.set(endPoint.key, endPoint.offset, "text");
  $setSelection(next);
}

export function $writePlainTextContent(text: string, selection?: PlainSelection): void {
  const root = $getRoot();
  root.clear();
  const lines = text.split("\n");
  if (lines.length === 0) {
    root.append($createParagraphNode());
  } else {
    for (const line of lines) {
      const paragraph = $createParagraphNode();
      if (line.length > 0) {
        paragraph.append($createTextNode(line));
      }
      root.append(paragraph);
    }
  }
  if (selection !== undefined) {
    $applyRangeSelection(root, selection);
  }
}

export function readPlainTextState(editor: LexicalEditor): {
  text: string;
  selection: PlainSelection;
} {
  let snapshot = { text: "", selection: { start: 0, end: 0 } };
  editor.getEditorState().read(() => {
    snapshot = $readPlainTextState();
  });
  return snapshot;
}

export function writePlainTextContent(
  editor: LexicalEditor,
  text: string,
  selection?: PlainSelection,
): void {
  editor.update(() => {
    $writePlainTextContent(text, selection);
  });
}

export function selectionFromRange(raw: RangeSelection): PlainSelection {
  const root = $getRoot();
  const anchor = $offsetForPoint(root, raw.anchor);
  const focus = $offsetForPoint(root, raw.focus);
  return { start: Math.min(anchor, focus), end: Math.max(anchor, focus) };
}

function splitTrailingWhitespace(wire: string): { core: string; trailing: string } {
  const match = /^([\s\S]*?)(\s+)$/u.exec(wire);
  if (match === null) return { core: wire, trailing: "" };
  return { core: match[1], trailing: match[2] };
}

function $pruneComposerParagraphs(): void {
  const root = $getRoot();
  const paragraphs = root.getChildren().filter($isParagraphNode);
  for (const paragraph of paragraphs) {
    if (paragraph.getTextContent().length > 0) continue;
    if (root.getChildrenSize() <= 1) continue;
    paragraph.remove();
  }
}

export function $replaceTextRange(
  start: number,
  end: number,
  wire: string,
  token?: ComposerTokenPayload,
): void {
  const root = $getRoot();
  $applyRangeSelection(root, { start, end });
  if (token !== undefined) {
    const { core, trailing } = splitTrailingWhitespace(wire);
    const nodes: LexicalNode[] = [$createComposerTokenNode({ ...token, wire: core })];
    if (trailing.length > 0) {
      nodes.push($createTextNode(trailing));
    }
    $insertNodes(nodes);
    $pruneComposerParagraphs();
    return;
  }
  $insertNodes([$createTextNode(wire)]);
  $pruneComposerParagraphs();
}

export function replaceEditorRange(
  editor: LexicalEditor,
  start: number,
  end: number,
  wire: string,
  token?: ComposerTokenPayload,
): void {
  editor.update(() => {
    $replaceTextRange(start, end, wire, token);
  });
}