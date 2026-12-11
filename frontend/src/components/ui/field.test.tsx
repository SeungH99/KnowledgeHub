import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Field } from "./field";

describe("Field", () => {
  it("shows a visible label tied to the input", () => {
    render(<Field label="로그인 ID" autoComplete="username" />);

    const input = screen.getByLabelText("로그인 ID");
    expect(input.tagName).toBe("INPUT");
    expect(input.getAttribute("autocomplete")).toBe("username");
    expect(screen.getByText("로그인 ID").tagName).toBe("LABEL");
  });

  it("is 44px tall with a control border and an 8px radius", () => {
    render(<Field label="로그인 ID" />);

    const names = screen.getByLabelText("로그인 ID").className.split(/\s+/);
    expect(names).toContain("h-touch-target");
    expect(names).toContain("border-border-control");
    expect(names).toContain("rounded-lg");
  });

  it("marks a required field in words and for assistive tech", () => {
    render(<Field label="비밀번호" type="password" required />);

    const input = screen.getByLabelText(/비밀번호/);
    expect(input.hasAttribute("required")).toBe(true);
    expect(screen.getByText("(필수)")).toBeTruthy();
  });

  it("connects help text with aria-describedby", () => {
    render(<Field label="이름" help="한글 이름을 입력하세요" />);

    const input = screen.getByLabelText("이름");
    const help = screen.getByText("한글 이름을 입력하세요");
    expect(input.getAttribute("aria-describedby")).toBe(help.id);
  });

  it("flags an error with aria-invalid, a danger-text alert under the input and aria-describedby", () => {
    render(<Field label="로그인 ID" help="도움말" error="로그인 ID를 입력해 주세요." />);

    const input = screen.getByLabelText("로그인 ID");
    const alert = screen.getByRole("alert");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(alert.textContent).toContain("로그인 ID를 입력해 주세요.");
    expect(alert.className).toContain("text-danger-text");
    expect(input.getAttribute("aria-describedby")?.split(" ")).toContain(alert.id);
    expect(input.className).toContain("aria-invalid:border-danger-text");
  });

  it("has no alert and no aria-invalid when there is no error", () => {
    render(<Field label="로그인 ID" />);

    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByLabelText("로그인 ID").getAttribute("aria-invalid")).toBeNull();
  });

  it("gives every field its own ids so two fields never share a label", () => {
    render(
      <>
        <Field label="로그인 ID" />
        <Field label="비밀번호" type="password" />
      </>,
    );

    expect(screen.getByLabelText("로그인 ID").id).not.toBe(screen.getByLabelText("비밀번호").id);
  });

  it("forwards the ref so a screen can move focus to the first error field", () => {
    let node: HTMLInputElement | null = null;
    render(<Field label="로그인 ID" ref={(element) => { node = element; }} />);

    expect(node).toBe(screen.getByLabelText("로그인 ID"));
  });
});
