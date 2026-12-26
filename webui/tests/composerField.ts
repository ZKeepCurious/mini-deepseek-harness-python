import { screen, waitFor } from "@testing-library/react";
import { expect } from "vitest";

const COMPOSER_LABEL = "Message or run a task, / commands, @ files or sessions";

type ComposerTestWindow = Window & {
  __composerTestFill?: (text: string, selection?: { start: number; end: number }) => void;
  __composerTestWire?: () => string;
};

export function composerField(): HTMLElement {
  return screen.getByRole("textbox", { name: COMPOSER_LABEL });
}

export function composerText(): string {
  const wire = (window as ComposerTestWindow).__composerTestWire;
  if (typeof wire === "function") return wire();
  return composerField().textContent ?? "";
}

export async function fillComposer(
  value: string,
  selection?: { start: number; end: number },
): Promise<void> {
  await waitFor(() => expect((window as ComposerTestWindow).__composerTestFill).toBeTypeOf("function"));
  (window as ComposerTestWindow).__composerTestFill!(value, selection);
  await waitFor(() => expect(composerText()).toBe(value));
}