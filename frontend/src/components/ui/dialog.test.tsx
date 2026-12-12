import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Button } from "./button";
import { Dialog } from "./dialog";

function Example({ role, closeOnEscape }: { role?: "alertdialog" | "dialog"; closeOnEscape?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <main>
        <Button onClick={() => setOpen(true)}>삭제</Button>
      </main>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title="이 대화를 삭제할까요?"
        role={role}
        closeOnEscape={closeOnEscape}
        actions={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>취소</Button>
            <Button variant="danger">대화 삭제</Button>
          </>
        }
      >
        "발주 전 승인"의 질문과 답변이 바로 지워집니다.
      </Dialog>
    </>
  );
}

afterEach(() => vi.useRealTimers());

describe("Dialog (DR26)", () => {
  it("renders nothing while closed", () => {
    render(<Example />);

    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("opens as a modal alertdialog named by its title and described by its body", async () => {
    render(<Example />);
    await userEvent.click(screen.getByRole("button", { name: "삭제" }));

    const dialog = screen.getByRole("alertdialog", { name: "이 대화를 삭제할까요?" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.getAttribute("aria-describedby")).toBeTruthy();
    expect(document.getElementById(dialog.getAttribute("aria-describedby") as string)?.textContent).toContain("바로 지워집니다");
  });

  it("can be a plain dialog when it holds inputs (session expiry, scope pickers)", async () => {
    render(<Example role="dialog" />);
    await userEvent.click(screen.getByRole("button", { name: "삭제" }));

    expect(screen.getByRole("dialog", { name: "이 대화를 삭제할까요?" })).toBeTruthy();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("puts focus on the title when it opens", async () => {
    render(<Example />);
    await userEvent.click(screen.getByRole("button", { name: "삭제" }));

    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "이 대화를 삭제할까요?" }));
  });

  it("closes on [취소] and Esc and returns focus to the button that opened it", async () => {
    render(<Example />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "삭제" }));
    await user.click(screen.getByRole("button", { name: "취소" }));
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "삭제" }));

    await user.click(screen.getByRole("button", { name: "삭제" }));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog", { hidden: true })).toBeNull());
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "삭제" }));
  });

  it("does not close when the scrim is clicked", async () => {
    render(<Example />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "삭제" }));

    await user.click(screen.getByTestId("dialog-scrim"));

    expect(screen.getByRole("alertdialog")).toBeTruthy();
  });

  it("stays open on Esc when it is the session-expired dialog", async () => {
    render(<Example role="dialog" closeOnEscape={false} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "삭제" }));

    await user.keyboard("{Escape}");

    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("keeps Tab between its own buttons and blocks the page behind", async () => {
    render(<Example />);
    const user = await (async () => {
      const u = userEvent.setup();
      await u.click(screen.getByRole("button", { name: "삭제" }));
      return u;
    })();

    expect(document.querySelector("main")?.closest("[inert]")).not.toBeNull();
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "취소" }));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "대화 삭제" }));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "취소" }));
  });

  it("stays mounted for the 250ms exit animation, then goes away", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<Example />);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("button", { name: "삭제" }));

    await user.click(screen.getByRole("button", { name: "취소" }));
    expect(screen.getByRole("alertdialog", { hidden: true }).className).toContain("motion-safe:animate-dialog-out");

    await act(async () => {
      vi.advanceTimersByTime(260);
    });
    expect(screen.queryByRole("alertdialog", { hidden: true })).toBeNull();
  });

  it("leaves at once when the user prefers reduced motion", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), media: query, addEventListener() {}, removeEventListener() {} }));
    render(<Example />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "삭제" }));

    await user.click(screen.getByRole("button", { name: "취소" }));

    expect(screen.queryByRole("alertdialog", { hidden: true })).toBeNull();
    vi.unstubAllGlobals();
  });
});
