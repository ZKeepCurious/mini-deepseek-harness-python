import { createEditor } from "lexical";
import {
  $createParagraphNode,
  $createRangeSelection,
  $createTextNode,
  $getRoot,
  $setSelection,
  KEY_BACKSPACE_COMMAND,
} from "lexical";
import { describe, expect, it } from "vitest";
import { registerComposerTokenKeyboard } from "../src/composer/lexical/composerTokenKeyboard";
import { $createComposerTokenNode, ComposerTokenNode } from "../src/composer/lexical/tokenNode";

describe("registerComposerTokenKeyboard", () => {
  it("intercepts backspace beside a command chip", () => {
    const editor = createEditor({
      namespace: "composer-token-keyboard-test",
      nodes: [ComposerTokenNode],
    });
    const rootElement = document.createElement("div");
    document.body.appendChild(rootElement);
    editor.setRootElement(rootElement);
    registerComposerTokenKeyboard(editor);

    editor.update(() => {
      const root = $getRoot();
      root.clear();
      const paragraph = $createParagraphNode();
      paragraph.append(
        $createComposerTokenNode({
          kind: "command",
          wire: "/plan",
          label: "/plan",
        }),
      );
      const args = $createTextNode("tail");
      paragraph.append(args);
      root.append(paragraph);
      const selection = $createRangeSelection();
      selection.anchor.set(args.getKey(), 0, "text");
      selection.focus.set(args.getKey(), 0, "text");
      $setSelection(selection);
    });

    let handled = false;
    editor.update(() => {
      handled = editor.dispatchCommand(
        KEY_BACKSPACE_COMMAND,
        new KeyboardEvent("keydown", { key: "Backspace" }),
      );
    });
    expect(handled).toBe(true);
  });
});