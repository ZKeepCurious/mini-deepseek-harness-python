import type { LexicalNode, NodeKey, SerializedLexicalNode, Spread } from "lexical";
import { DecoratorNode } from "lexical";

export type ComposerTokenKind = "command" | "skill" | "file" | "directory" | "session";

export type ComposerTokenPayload = {
  kind: ComposerTokenKind;
  /** Wire-safe text appended to the session prompt (includes trailing space when needed). */
  wire: string;
  /** Human-readable chip label (must not replace wire on submit). */
  label: string;
};

export type SerializedComposerTokenNode = Spread<
  {
    kind: ComposerTokenKind;
    wire: string;
    label: string;
  },
  SerializedLexicalNode
>;

export class ComposerTokenNode extends DecoratorNode<null> {
  __kind: ComposerTokenKind;
  __wire: string;
  __label: string;

  static getType(): string {
    return "composer-token";
  }

  static clone(node: ComposerTokenNode): ComposerTokenNode {
    return new ComposerTokenNode(
      node.__kind,
      node.__wire,
      node.__label,
      node.__key,
    );
  }

  static importJSON(serialized: SerializedComposerTokenNode): ComposerTokenNode {
    return $createComposerTokenNode({
      kind: serialized.kind,
      wire: serialized.wire,
      label: serialized.label,
    });
  }

  constructor(kind: ComposerTokenKind, wire: string, label: string, key?: NodeKey) {
    super(key);
    this.__kind = kind;
    this.__wire = wire;
    this.__label = label;
  }

  exportJSON(): SerializedComposerTokenNode {
    return {
      type: ComposerTokenNode.getType(),
      version: 1,
      kind: this.__kind,
      wire: this.__wire,
      label: this.__label,
    };
  }

  getTextContent(): string {
    return this.__wire;
  }

  getKind(): ComposerTokenKind {
    return this.__kind;
  }

  getWire(): string {
    return this.__wire;
  }

  getLabel(): string {
    return this.__label;
  }

  createDOM(): HTMLElement {
    const span = document.createElement("span");
    span.className = `composer-token composer-token--${this.__kind}`;
    span.textContent = this.__label;
    span.setAttribute("data-composer-token", "true");
    return span;
  }

  updateDOM(): false {
    return false;
  }

  decorate(): null {
    return null;
  }

  isInline(): boolean {
    return true;
  }

  isKeyboardSelectable(): boolean {
    return true;
  }
}

export function $createComposerTokenNode(payload: ComposerTokenPayload): ComposerTokenNode {
  return new ComposerTokenNode(payload.kind, payload.wire, payload.label);
}

export function $isComposerTokenNode(
  node: LexicalNode | null | undefined,
): node is ComposerTokenNode {
  return node instanceof ComposerTokenNode;
}