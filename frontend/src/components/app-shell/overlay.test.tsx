import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Overlay } from "./overlay";

function Example({ side = "left" as "left" | "right" }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <header data-behind>
        <button aria-expanded={open} onClick={() => setOpen(true)}>메뉴 열기</button>
      </header>
      <main data-behind>
        <a href="#x">본문 링크</a>
      </main>
      <Overlay
        open={open}
        onClose={() => setOpen(false)}
        side={side}
        label="메뉴"
        getInertTargets={() => Array.from(document.querySelectorAll("[data-behind]"))}
      >
        <button onClick={() => setOpen(false)}>메뉴 닫기</button>
        <a href="#a">질의</a>
      </Overlay>
    </>
  );
}

describe("Overlay (kh-overlay: 서랍과 시트)", () => {
  it("is a hidden, inert dialog while closed so its links never reach Tab", () => {
    render(<Example />);

    const dialog = screen.getByRole("dialog", { name: "메뉴", hidden: true });
    expect(dialog.closest("[inert]")).not.toBeNull();
    expect(dialog.closest(".invisible")).not.toBeNull();
  });

  it("opens as a modal dialog: aria-modal, focus inside, everything behind inert", async () => {
    render(<Example />);
    await userEvent.click(screen.getByRole("button", { name: "메뉴 열기" }));

    const dialog = screen.getByRole("dialog", { name: "메뉴" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.contains(document.activeElement)).toBe(true);
    for (const behind of document.querySelectorAll("[data-behind]")) expect(behind.hasAttribute("inert")).toBe(true);
  });

  it("closes with Esc and gives focus back to the button that opened it", async () => {
    render(<Example />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "메뉴 열기" }));

    await user.keyboard("{Escape}");

    expect(document.activeElement).toBe(screen.getByRole("button", { name: "메뉴 열기" }));
    expect(screen.getByRole("dialog", { name: "메뉴", hidden: true }).closest("[inert]")).not.toBeNull();
  });

  it("closes when the scrim is pressed", async () => {
    render(<Example />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "메뉴 열기" }));

    await user.click(screen.getByTestId("overlay-scrim"));

    expect(document.activeElement).toBe(screen.getByRole("button", { name: "메뉴 열기" }));
  });

  it("traps Tab inside while open", async () => {
    render(<Example />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "메뉴 열기" }));

    await user.tab();
    await user.tab();
    await user.tab();

    expect(screen.getByRole("dialog", { name: "메뉴" }).contains(document.activeElement)).toBe(true);
  });

  it("left drawer uses shadow-drawer and sidebar-width, right sheet uses shadow-sheet and panel-width", () => {
    const { unmount } = render(<Example side="left" />);
    let panel = screen.getByRole("dialog", { hidden: true });
    expect(panel.className).toContain("shadow-drawer");
    expect(panel.className).toContain("sidebar-width");
    unmount();

    render(<Example side="right" />);
    panel = screen.getByRole("dialog", { hidden: true });
    expect(panel.className).toContain("shadow-sheet");
    expect(panel.className).toContain("panel-width");
  });

  it("stacks at layer 40, slides 300ms in and 250ms out on the ease-out curve, and does so only when motion is allowed", () => {
    render(<Example />);
    const overlay = screen.getByRole("dialog", { hidden: true }).parentElement as HTMLElement;
    const panel = screen.getByRole("dialog", { hidden: true });

    expect(overlay.className).toContain("z-40");
    expect(panel.className).toContain("motion-safe:duration-250");
    expect(panel.className).toContain("motion-safe:ease-ui-out");
    expect(panel.className).toContain("motion-safe:data-[open=true]:duration-300");
  });
});

describe("Overlay 이름 연결", () => {
  it("can be named by a heading inside it (aria-labelledby) instead of a fixed label", () => {
    render(
      <Overlay open onClose={() => undefined} side="right" labelledBy="ph" getInertTargets={() => []}>
        <h2 id="ph">출처 1/2</h2>
      </Overlay>,
    );

    const dialog = screen.getByRole("dialog", { name: "출처 1/2" });
    expect(dialog.getAttribute("aria-labelledby")).toBe("ph");
    expect(dialog.hasAttribute("aria-label")).toBe(false);
  });
});
