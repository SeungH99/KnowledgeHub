import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Button, buttonVariants } from "./button";

describe("Button", () => {
  it("is a plain button that never submits a form by accident", () => {
    render(<Button>로그인</Button>);

    expect(screen.getByRole("button", { name: "로그인" }).getAttribute("type")).toBe("button");
  });

  it("lets a form's submit button opt in", () => {
    render(<Button type="submit">로그인</Button>);

    expect(screen.getByRole("button", { name: "로그인" }).getAttribute("type")).toBe("submit");
  });

  it.each([
    ["primary", ["bg-primary", "text-on-primary", "hover:bg-primary-hover", "active:bg-primary-hover"]],
    ["secondary", ["bg-surface", "text-text", "border-border-control", "hover:bg-background", "active:bg-background"]],
    ["ghost", ["bg-transparent", "text-text-secondary", "hover:bg-surface-muted", "hover:text-text", "active:bg-surface-muted"]],
    ["danger", ["bg-surface", "text-danger-text", "border-danger", "hover:bg-danger-bg", "active:bg-danger-bg"]],
  ] as const)("%s uses the DS tokens, with :active the same as :hover (DR29)", (variant, classes) => {
    render(<Button variant={variant}>확인</Button>);

    const names = screen.getByRole("button").className.split(/\s+/);
    for (const name of classes) expect(names, name).toContain(name);
  });

  it("is 44px tall with a 6px radius and no pill shape", () => {
    render(<Button>확인</Button>);

    const names = screen.getByRole("button").className.split(/\s+/);
    expect(names).toContain("h-touch-target");
    expect(names).toContain("rounded-md");
    expect(names).not.toContain("rounded-full");
  });

  it("is a 44x44 square in the icon size and still needs an accessible name from the caller", () => {
    render(<Button size="icon" variant="ghost" aria-label="메뉴 열기" />);

    const names = screen.getByRole("button", { name: "메뉴 열기" }).className.split(/\s+/);
    expect(names).toContain("w-touch-target");
    expect(names).toContain("h-touch-target");
  });

  it("while busy: announces aria-busy, swaps in a spinner and ignores further clicks (duplicate submit guard)", async () => {
    const onClick = vi.fn();
    render(
      <Button busy onClick={onClick}>
        로그인 중
      </Button>,
    );

    const button = screen.getByRole("button", { name: "로그인 중" });
    expect(button.getAttribute("aria-busy")).toBe("true");
    expect(button.querySelector("svg")).not.toBeNull();
    await userEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("keeps focus on a busy button (aria-disabled instead of disabled)", async () => {
    render(<Button busy>로그인 중</Button>);

    const button = screen.getByRole("button");
    button.focus();

    expect(document.activeElement).toBe(button);
    expect(button.hasAttribute("disabled")).toBe(false);
  });

  it("uses the disabled attribute plus 0.45 opacity when disabled", () => {
    render(<Button disabled>확인</Button>);

    const button = screen.getByRole("button") as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(button.className).toContain("disabled:opacity-45");
  });

  it("clicks when idle", async () => {
    const onClick = vi.fn();
    render(<Button onClick={onClick}>확인</Button>);

    await userEvent.click(screen.getByRole("button"));

    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("buttonVariants styles a link as a button without changing the element", () => {
    render(<a href="/login" className={buttonVariants({ variant: "secondary" })}>로그인으로</a>);

    expect(screen.getByRole("link", { name: "로그인으로" }).className).toContain("border-border-control");
  });

  it("a link styled with buttonVariants drops the transparent border that the colored variants replace", () => {
    const secondary = buttonVariants({ variant: "secondary" }).split(/\s+/);
    const danger = buttonVariants({ variant: "danger" }).split(/\s+/);

    expect(secondary).toContain("border-border-control");
    expect(secondary).not.toContain("border-transparent");
    expect(danger).toContain("border-danger");
    expect(danger).not.toContain("border-transparent");
    expect(buttonVariants({ variant: "primary" }).split(/\s+/)).toContain("border-transparent");
  });

  it("animates colors only when the user allows motion", () => {
    render(<Button>확인</Button>);

    expect(screen.getByRole("button").className).toContain("motion-safe:transition-colors");
  });
});
