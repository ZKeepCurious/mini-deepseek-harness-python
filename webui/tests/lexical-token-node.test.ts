import { createEditor } from "lexical";
import { describe, expect, it } from "vitest";
import {
  $createComposerTokenNode,
  ComposerTokenNode,
} from "../src/composer/lexical/tokenNode";

const editor = createEditor({ nodes: [ComposerTokenNode] });

describe("ComposerTokenNode", () => {
  it("uses wire text for serialization and label for DOM display", () => {
    editor.update(() => {
      const node = $createComposerTokenNode({
        kind: "command",
        wire: "/plan ",
        label: "/plan",
      });
      expect(node.getTextContent()).toBe("/plan ");
      expect(node.getKind()).toBe("command");
      const dom = node.createDOM();
      expect(dom.className).toContain("composer-token--command");
      expect(dom.textContent).toBe("/plan");
      expect(dom.getAttribute("data-composer-token")).toBe("true");
    });
  });

  it("round-trips through JSON", () => {
    editor.update(() => {
      const original = $createComposerTokenNode({
        kind: "session",
        wire: "@[Title](dsh-session:abc) ",
        label: "Title",
      });
      const restored = ComposerTokenNode.importJSON(original.exportJSON());
      expect(restored.getTextContent()).toBe(original.getTextContent());
      expect(restored.getLabel()).toBe("Title");
    });
  });
});