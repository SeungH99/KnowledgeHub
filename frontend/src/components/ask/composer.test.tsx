import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Composer } from "./composer";

function Harness({ locked = false, error = null, onSubmit = () => undefined, initial = "" }: { locked?: boolean; error?: string | null; onSubmit?: () => void; initial?: string }) {
  const [value, setValue] = useState(initial);
  return <Composer value={value} onChange={setValue} onSubmit={onSubmit} locked={locked} error={error} scope={<button type="button">범위: 볼 수 있는 모든 문서</button>} />;
}
const input = () => screen.getByRole("textbox", { name: "질문" });

describe("Composer (DR29)", () => {
  it("has a hidden label 질문, the placeholder and the key hint wired by aria-describedby", () => {
    render(<Harness />);

    expect(input().getAttribute("placeholder")).toBe("질문을 입력하세요");
    const describedBy = input().getAttribute("aria-describedby") ?? "";
    expect(describedBy.split(" ").some((id) => document.getElementById(id)?.textContent === "Enter 보내기 · Shift+Enter 줄바꿈")).toBe(true);
    expect(screen.getByText("질문", { selector: "label" }).className).toContain("sr-only");
  });

  it("sends on Enter and does not insert a newline", async () => {
    const onSubmit = vi.fn();
    render(<Harness onSubmit={onSubmit} initial="발주 전에 필요한 승인은?" />);

    await userEvent.type(input(), "{Enter}");

    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect((input() as HTMLTextAreaElement).value).toBe("발주 전에 필요한 승인은?");
  });

  it("inserts a newline on Shift+Enter and does not send", async () => {
    const onSubmit = vi.fn();
    render(<Harness onSubmit={onSubmit} />);

    await userEvent.type(input(), "첫 줄{Shift>}{Enter}{/Shift}둘째 줄");

    expect(onSubmit).not.toHaveBeenCalled();
    expect((input() as HTMLTextAreaElement).value).toBe("첫 줄\n둘째 줄");
  });

  it("does not send on the Enter that confirms a Hangul composition (isComposing)", () => {
    const onSubmit = vi.fn();
    render(<Harness onSubmit={onSubmit} initial="발주" />);

    fireEvent.keyDown(input(), { key: "Enter", isComposing: true });

    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("does not send on keyCode 229 either (browsers that report the IME Enter that way)", () => {
    const onSubmit = vi.fn();
    render(<Harness onSubmit={onSubmit} initial="발주" />);

    fireEvent.keyDown(input(), { key: "Enter", keyCode: 229 });

    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("sends with the [질문] button", async () => {
    const onSubmit = vi.fn();
    render(<Harness onSubmit={onSubmit} initial="발주" />);

    await userEvent.click(screen.getByRole("button", { name: "질문" }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("locks while an answer is being made without losing focus: readonly + aria-disabled, never disabled", async () => {
    const onSubmit = vi.fn();
    render(<Harness locked onSubmit={onSubmit} initial="이전 질문" />);
    input().focus();

    const field = input() as HTMLTextAreaElement;
    expect(field.readOnly).toBe(true);
    expect(field.disabled).toBe(false);
    expect(field.getAttribute("aria-disabled")).toBe("true");
    expect(field.getAttribute("placeholder")).toBe("답변이 끝나면 질문할 수 있습니다.");
    expect(document.activeElement).toBe(field);
    expect((field.getAttribute("aria-describedby") ?? "").split(" ").some((id) => document.getElementById(id)?.textContent === "답변이 끝나면 질문할 수 있습니다.")).toBe(true);

    await userEvent.type(field, "{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "질문" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "질문" }).getAttribute("aria-disabled")).toBe("true");
  });

  it("shows an input error in an always-present alert region, marks the field invalid and names the error first", () => {
    const { rerender } = render(<Harness />);
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toBe("");

    rerender(<Harness error="질문을 입력해 주세요." />);

    expect(screen.getByRole("alert")).toBe(alert);
    expect(alert.textContent).toBe("질문을 입력해 주세요.");
    expect(input().getAttribute("aria-invalid")).toBe("true");
    expect((input().getAttribute("aria-describedby") ?? "").split(" ")[0]).toBe(alert.id);
  });

  it("puts the scope chip slot above the field", () => {
    render(<Harness />);

    const chip = screen.getByRole("button", { name: "범위: 볼 수 있는 모든 문서" });
    expect(chip.compareDocumentPosition(input()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("gives the [질문] button the screen's only primary look", () => {
    render(<Harness />);

    expect(screen.getByRole("button", { name: "질문" }).className).toContain("bg-primary");
  });
});
