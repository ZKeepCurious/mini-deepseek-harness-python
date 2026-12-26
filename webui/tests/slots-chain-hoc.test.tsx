import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ChatView } from "../src/ui/ChatView";
import { clearSlotsForTests, registerChainSlot } from "../src/slots/registry";
import type { ConversationEmptySlotContext } from "../src/slots/bootstrap";

afterEach(() => {
  clearSlotsForTests();
});

describe("SlotChain in ChatView", () => {
  it("renders a chain winner over the default empty copy", () => {
    registerChainSlot<ConversationEmptySlotContext, "blank">("conversation.content.empty", {
      id: "demo.blank",
      priority: 0,
      select: (ctx) => (ctx.blankSession ? "blank" : null),
      render: () => <div className="empty">链式空白提示</div>,
    });
    render(<ChatView events={[]} running={false} blankSession />);
    expect(screen.getByText("链式空白提示")).toBeTruthy();
    expect(
      document.querySelector('[data-slot="conversation.content.empty"]'),
    ).not.toBeNull();
  });
});