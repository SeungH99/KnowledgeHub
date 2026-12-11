import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { useModalLayer } from "./use-modal-layer";

function Harness({ onClose = () => undefined, closeOnEscape = true }: { onClose?: () => void; closeOnEscape?: boolean }) {
  const [open, setOpen] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  useModalLayer({
    open,
    containerRef: container,
    onClose: () => {
      onClose();
      setOpen(false);
    },
    closeOnEscape,
    getInertTargets: () => Array.from(document.querySelectorAll("[data-behind]")),
  });
  return (
    <>
      <button onClick={() => setOpen(true)}>열기</button>
      <main data-behind>
        <a href="#behind">뒤 링크</a>
      </main>
      <div ref={container} tabIndex={-1} hidden={!open} aria-label="층">
        <button>첫째</button>
        <button>둘째</button>
      </div>
    </>
  );
}

async function openLayer() {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "열기" }));
  return user;
}

describe("useModalLayer", () => {
  it("moves focus into the layer when it opens", async () => {
    render(<Harness />);

    await openLayer();

    expect(document.activeElement).toBe(screen.getByLabelText("층", { selector: "div" }));
  });

  it("keeps Tab inside the layer, wrapping last to first", async () => {
    render(<Harness />);
    const user = await openLayer();

    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "첫째" }));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "둘째" }));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "첫째" }));
  });

  it("wraps Shift+Tab from the first control to the last", async () => {
    render(<Harness />);
    const user = await openLayer();
    await user.tab();

    await user.tab({ shift: true });

    expect(document.activeElement).toBe(screen.getByRole("button", { name: "둘째" }));
  });

  it("closes on Escape and gives focus back to the opener", async () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    const user = await openLayer();

    await user.keyboard("{Escape}");

    expect(onClose).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "열기" }));
  });

  it("ignores Escape when the layer must not be dismissed that way (session-expired dialog)", async () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} closeOnEscape={false} />);
    const user = await openLayer();

    await user.keyboard("{Escape}");

    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText("층", { selector: "div" }).hidden).toBe(false);
  });

  it("makes the content behind inert only while open", async () => {
    render(<Harness />);
    const behind = document.querySelector("[data-behind]") as HTMLElement;
    expect(behind.hasAttribute("inert")).toBe(false);

    const user = await openLayer();
    expect(behind.hasAttribute("inert")).toBe(true);

    await user.keyboard("{Escape}");
    expect(behind.hasAttribute("inert")).toBe(false);
  });

  it("does not remove an inert attribute that was already there", async () => {
    render(<Harness />);
    const behind = document.querySelector("[data-behind]") as HTMLElement;
    behind.setAttribute("inert", "");

    const user = await openLayer();
    await user.keyboard("{Escape}");

    expect(behind.hasAttribute("inert")).toBe(true);
  });

  it("pulls focus back in when something moves it outside the layer", async () => {
    render(<Harness />);
    await openLayer();

    (document.querySelector("[data-behind] a") as HTMLElement).focus();

    expect(screen.getByLabelText("층", { selector: "div" }).contains(document.activeElement)).toBe(true);
  });

  it("releases inert and listeners when the component unmounts while open", async () => {
    const { unmount } = render(<Harness />);
    const behind = document.querySelector("[data-behind]") as HTMLElement;
    await openLayer();

    unmount();

    expect(behind.hasAttribute("inert")).toBe(false);
  });
});

function Stacked({ onOuterClose, onInnerClose }: { onOuterClose: () => void; onInnerClose: () => void }) {
  const [inner, setInner] = useState(false);
  const outerRef = useRef<HTMLDivElement>(null);
  const innerRef = useRef<HTMLDivElement>(null);
  useModalLayer({ open: true, containerRef: outerRef, onClose: onOuterClose });
  useModalLayer({
    open: inner,
    containerRef: innerRef,
    onClose: () => {
      onInnerClose();
      setInner(false);
    },
  });
  return (
    <>
      <div ref={outerRef} tabIndex={-1} aria-label="바깥 층">
        <button onClick={() => setInner(true)}>안쪽 열기</button>
        <div
          role="menu"
          onKeyDown={(event) => {
            if (event.key === "Escape") event.preventDefault();
          }}
        >
          <button>메뉴 항목</button>
        </div>
      </div>
      <div ref={innerRef} tabIndex={-1} hidden={!inner} aria-label="안쪽 층">
        <button>안쪽 버튼</button>
      </div>
    </>
  );
}

describe("useModalLayer stacking", () => {
  it("lets a control inside the layer take Escape first (a menu closing itself does not close the drawer)", async () => {
    const onOuterClose = vi.fn();
    render(<Stacked onOuterClose={onOuterClose} onInnerClose={() => undefined} />);
    const user = userEvent.setup();
    screen.getByRole("button", { name: "메뉴 항목" }).focus();

    await user.keyboard("{Escape}");

    expect(onOuterClose).not.toHaveBeenCalled();
  });

  it("only the topmost layer handles Escape", async () => {
    const onOuterClose = vi.fn();
    const onInnerClose = vi.fn();
    render(<Stacked onOuterClose={onOuterClose} onInnerClose={onInnerClose} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "안쪽 열기" }));

    await user.keyboard("{Escape}");

    expect(onInnerClose).toHaveBeenCalledTimes(1);
    expect(onOuterClose).not.toHaveBeenCalled();
  });

  it("the layer underneath does not pull focus back out of the topmost layer", async () => {
    render(<Stacked onOuterClose={() => undefined} onInnerClose={() => undefined} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "안쪽 열기" }));

    expect(screen.getByLabelText("안쪽 층", { selector: "div" }).contains(document.activeElement)).toBe(true);
    await user.tab();
    expect(screen.getByLabelText("안쪽 층", { selector: "div" }).contains(document.activeElement)).toBe(true);
  });

  it("the layer underneath handles Escape again once the top one is gone", async () => {
    const onOuterClose = vi.fn();
    render(<Stacked onOuterClose={onOuterClose} onInnerClose={() => undefined} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "안쪽 열기" }));
    await user.keyboard("{Escape}");

    await user.keyboard("{Escape}");

    expect(onOuterClose).toHaveBeenCalledTimes(1);
  });
});
