import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Rail } from "./rail";

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...props}>{children}</a>
  ),
}));

const ORG = "11111111-1111-4111-8111-111111111111";
const renderRail = (role: "ADMIN" | "MEMBER" | "DEMO" = "ADMIN", pathname = `/o/${ORG}/ask`, onExpand = () => undefined) =>
  render(<Rail role={role} orgId={ORG} pathname={pathname} onExpand={onExpand} expanded={false} className="" />);

describe("Rail (768~1279px 접힌 사이드바, 64px)", () => {
  it("is the main-menu navigation landmark", () => {
    renderRail();

    expect(screen.getByRole("navigation", { name: "주 메뉴" })).toBeTruthy();
  });

  it("has the five icon controls for an ADMIN, each named by aria-label", () => {
    renderRail("ADMIN");

    expect(screen.getByRole("button", { name: "사이드바 펼치기" })).toBeTruthy();
    for (const name of ["새 대화", "질의", "문서 관리", "접근 판정 확인"]) expect(screen.getByRole("link", { name })).toBeTruthy();
  });

  it("hides the admin icon for a MEMBER and names the explorer 문서", () => {
    renderRail("MEMBER");

    expect(screen.queryByRole("link", { name: "접근 판정 확인" })).toBeNull();
    expect(screen.queryByRole("link", { name: "문서 관리" })).toBeNull();
    expect(screen.getByRole("link", { name: "문서" })).toBeTruthy();
  });

  it("marks the current screen with aria-current=page and a bordered surface-muted look", () => {
    renderRail("ADMIN", `/o/${ORG}/documents`);

    const current = screen.getByRole("link", { name: "문서 관리" });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.className).toContain("bg-surface-muted");
    expect(current.className).toContain("shadow-[inset_0_0_0_1px_var(--color-border-control)]");
    expect(screen.getByRole("link", { name: "질의" }).getAttribute("aria-current")).toBeNull();
  });

  it("keeps every target 44x44 with 8px between them", () => {
    renderRail();

    for (const control of [screen.getByRole("button", { name: "사이드바 펼치기" }), screen.getByRole("link", { name: "질의" })]) {
      expect(control.className).toContain("w-touch-target");
      expect(control.className).toContain("h-touch-target");
    }
    expect(screen.getByRole("navigation").className).toContain("gap-space-sm");
  });

  it("expands the sidebar drawer from the expand button", async () => {
    const onExpand = vi.fn();
    renderRail("ADMIN", `/o/${ORG}/ask`, onExpand);

    await userEvent.click(screen.getByRole("button", { name: "사이드바 펼치기" }));

    expect(onExpand).toHaveBeenCalledTimes(1);
  });

  it("announces the expand button as opening a dialog", () => {
    renderRail();

    const button = screen.getByRole("button", { name: "사이드바 펼치기" });
    expect(button.getAttribute("aria-haspopup")).toBe("dialog");
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });
});

describe("rail name tooltips (DR29)", () => {
  it("shows the same words as the aria-label, hidden from assistive tech, with no tooltip role or describedby", () => {
    const { container } = renderRail();

    const tips = Array.from(container.querySelectorAll("[data-tip]"));
    expect(tips.map((tip) => tip.textContent)).toEqual(["사이드바 펼치기", "새 대화", "질의", "문서 관리", "접근 판정 확인"]);
    for (const tip of tips) expect(tip.getAttribute("aria-hidden")).toBe("true");
    expect(container.querySelector("[role=tooltip]")).toBeNull();
    expect(container.querySelector("[aria-describedby]")).toBeNull();
  });

  it("appears on hover and keyboard focus only, at layer 50 on the text color", () => {
    const { container } = renderRail();

    const tip = container.querySelector("[data-tip]") as HTMLElement;
    expect(tip.className).toContain("hidden");
    expect(tip.className).toContain("group-hover/tip:block");
    expect(tip.className).toContain("group-has-[:focus-visible]/tip:block");
    expect(tip.className).toContain("z-50");
    expect(tip.className).toContain("bg-text");
    expect(tip.className).toContain("text-surface");
    expect(tip.className).toContain("pointer-events-none");
  });

  it("closes on Esc and shows again when focus or the pointer moves on", () => {
    const { container } = renderRail();
    const wrap = container.querySelector("[data-tipwrap]") as HTMLElement;
    const button = screen.getByRole("button", { name: "사이드바 펼치기" });

    button.focus();
    fireEvent.keyDown(button, { key: "Escape" });
    expect(wrap.getAttribute("data-dismissed")).toBe("true");

    fireEvent.mouseEnter(wrap);
    expect(wrap.getAttribute("data-dismissed")).toBeNull();
  });
});
