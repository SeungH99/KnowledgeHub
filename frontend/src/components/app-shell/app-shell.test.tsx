import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { resetCsrfToken } from "@/lib/api/client";
import { AppShell } from "./app-shell";

let pathname = "/o/11111111-1111-4111-8111-111111111111/ask";
vi.mock("next/navigation", () => ({ usePathname: () => pathname }));
vi.mock("next/link", () => ({
  default: ({ href, children, onClick, ...props }: { href: string; children: React.ReactNode; onClick?: () => void }) => (
    <a href={href} onClick={(event) => { event.preventDefault(); onClick?.(); }} {...props}>{children}</a>
  ),
}));

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const admin: Organization = { id: A, name: "새봄유통", role: "ADMIN" };
const member: Organization = { id: B, name: "한빛유통", role: "MEMBER" };
const session: Session = { user_id: "1", user: { display_name: "김서연" }, organizations: [admin, member] };
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });

let listeners: Array<(event: { matches: boolean }) => void>;
let wide: boolean;

beforeEach(() => {
  pathname = `/o/${A}/ask`;
  resetCsrfToken();
  listeners = [];
  wide = false;
  vi.stubGlobal("fetch", vi.fn(async () => json({ results: [{ id: "c1", title: "발주 전에 어떤 승인이 필요한가요?", updated_at: "x" }], next: null })));
  vi.stubGlobal("matchMedia", (query: string) => ({
    media: query,
    get matches() { return query.includes("1280") ? wide : false; },
    addEventListener: (_: string, listener: (event: { matches: boolean }) => void) => listeners.push(listener),
    removeEventListener: (_: string, listener: (event: { matches: boolean }) => void) => { listeners = listeners.filter((item) => item !== listener); },
  }));
});
afterEach(() => vi.unstubAllGlobals());

function shell(props: Partial<React.ComponentProps<typeof AppShell>> = {}) {
  return render(
    <AppShell session={session} org={admin} onSignOut={async () => undefined} onSwitchDemo={async () => undefined} {...props}>
      <h1 tabIndex={-1}>문서 질의</h1>
    </AppShell>,
  );
}
const drawer = (hidden = false) => screen.getByRole("dialog", { name: "메뉴", hidden });

describe("AppShell landmarks and skip link (DR23, a11y 검토)", () => {
  it("makes the skip link the first Tab stop and points it at the one main landmark", async () => {
    shell();
    const user = userEvent.setup();

    await user.tab();

    const skip = screen.getByRole("link", { name: "본문으로 건너뛰기" });
    expect(document.activeElement).toBe(skip);
    expect(skip.getAttribute("href")).toBe("#main");
    const main = screen.getByRole("main");
    expect(main.id).toBe("main");
    expect(main.getAttribute("tabindex")).toBe("-1");
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });

  it("hides the skip link until it has focus, then shows it at the top left above everything (layer 70)", () => {
    shell();

    const names = screen.getByRole("link", { name: "본문으로 건너뛰기" }).className.split(/\s+/);
    for (const name of ["sr-only", "focus:not-sr-only", "focus:fixed", "focus:z-70"]) expect(names, name).toContain(name);
  });

  it("names every navigation 주 메뉴 at every width", () => {
    shell();

    const navs = screen.getAllByRole("navigation", { hidden: true });
    expect(navs.length).toBeGreaterThanOrEqual(3);
    for (const nav of navs) expect(nav.getAttribute("aria-label")).toBe("주 메뉴");
  });

  it("shows the sidebar from 1280px, the rail from 768 to 1279 and the top bar below 768 (DR21)", () => {
    const { container } = shell();

    const sidebar = container.querySelector("[data-shell=sidebar]") as HTMLElement;
    const rail = container.querySelector("[data-shell=rail]") as HTMLElement;
    const topbar = container.querySelector("[data-shell=topbar]") as HTMLElement;
    expect(sidebar.className).toContain("hidden");
    expect(sidebar.className).toContain("xl:flex");
    expect(rail.className).toContain("hidden");
    expect(rail.className).toContain("md:max-xl:flex");
    expect(topbar.className).toContain("md:hidden");
  });
});

describe("sidebar content (DR1)", () => {
  it("has the wordmark, 새 대화, 지난 대화, the role menu, the organization switcher and 로그아웃", async () => {
    const { container } = shell();
    const sidebar = container.querySelector("[data-shell=sidebar]") as HTMLElement;

    expect(within(sidebar).getByText("KnowledgeHub")).toBeTruthy();
    expect(within(sidebar).getByRole("link", { name: "새 대화" }).getAttribute("href")).toBe(`/o/${A}/ask`);
    await waitFor(() => expect(within(sidebar).getByRole("link", { name: "발주 전에 어떤 승인이 필요한가요?" })).toBeTruthy());
    expect(within(sidebar).getAllByRole("link").map((link) => link.textContent)).toEqual(
      expect.arrayContaining(["질의", "문서 관리", "접근 판정 확인"]),
    );
    expect(within(sidebar).getByRole("link", { name: "새봄유통 ADMIN, 조직 전환" })).toBeTruthy();
    expect(within(sidebar).getByRole("button", { name: "로그아웃" })).toBeTruthy();
  });

  it("tells the user when signing out failed, and keeps them signed in on the page", async () => {
    const onSignOut = vi.fn(async () => {
      throw new Error("network");
    });
    const { container } = shell({ onSignOut });
    const sidebar = container.querySelector("[data-shell=sidebar]") as HTMLElement;

    await userEvent.click(within(sidebar).getByRole("button", { name: "로그아웃" }));

    const alert = await within(sidebar).findByRole("alert");
    expect(alert.textContent).toContain("로그아웃하지 못했습니다.");
    expect(alert.textContent).toContain("잠시 뒤 다시 시도해 주세요.");
    expect(within(sidebar).getByRole("button", { name: "로그아웃" }).getAttribute("aria-busy")).toBeNull();
  });

  it("marks the menu entry of the current screen", () => {
    pathname = `/o/${A}/documents`;
    const { container } = shell();
    const sidebar = container.querySelector("[data-shell=sidebar]") as HTMLElement;

    expect(within(sidebar).getByRole("link", { name: "문서 관리" }).getAttribute("aria-current")).toBe("page");
    expect(within(sidebar).getByRole("link", { name: "질의" }).getAttribute("aria-current")).toBeNull();
  });

  it("marks the open conversation in the list", async () => {
    pathname = `/o/${A}/ask/c1`;
    const { container } = shell();
    const sidebar = container.querySelector("[data-shell=sidebar]") as HTMLElement;

    await waitFor(() => expect(within(sidebar).getByRole("link", { name: "발주 전에 어떤 승인이 필요한가요?" }).getAttribute("aria-current")).toBe("true"));
  });

  it("signs out from the bottom button", async () => {
    const onSignOut = vi.fn(async () => undefined);
    const { container } = shell({ onSignOut });

    await userEvent.click(within(container.querySelector("[data-shell=sidebar]") as HTMLElement).getByRole("button", { name: "로그아웃" }));

    expect(onSignOut).toHaveBeenCalledTimes(1);
  });
});

describe("sidebar conversations follow the signed-in user", () => {
  it("reloads the conversation list when another user takes over the same organization", async () => {
    const view = shell();
    await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalledTimes(1));

    view.rerender(
      <AppShell session={{ ...session, user_id: "2" }} org={admin} onSignOut={async () => undefined} onSwitchDemo={async () => undefined}>
        <h1 tabIndex={-1}>문서 질의</h1>
      </AppShell>,
    );

    await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalledTimes(2));
  });
});

describe("drawer (768px 미만 메뉴 서랍, 레일에서 펼친 사이드바)", () => {
  it("opens from the top bar's menu button as a modal dialog named 메뉴 and focuses the close button", async () => {
    shell();
    const user = userEvent.setup();
    const open = screen.getByRole("button", { name: "메뉴 열기" });
    expect(open.getAttribute("aria-expanded")).toBe("false");

    await user.click(open);

    expect(open.getAttribute("aria-expanded")).toBe("true");
    expect(drawer().getAttribute("aria-modal")).toBe("true");
    expect(document.activeElement).toBe(within(drawer()).getByRole("button", { name: "메뉴 닫기" }));
  });

  it("makes the page behind inert while open: header, rail, sidebar and main", async () => {
    const { container } = shell();
    await userEvent.click(screen.getByRole("button", { name: "메뉴 열기" }));

    for (const part of ["topbar", "rail", "sidebar", "main"]) {
      expect((container.querySelector(`[data-shell=${part}]`) as HTMLElement).hasAttribute("inert"), part).toBe(true);
    }
    expect(drawer().closest("[inert]")).toBeNull();
  });

  it("closes with Esc and returns focus to the menu button", async () => {
    shell();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "메뉴 열기" }));

    await user.keyboard("{Escape}");

    expect(document.activeElement).toBe(screen.getByRole("button", { name: "메뉴 열기" }));
    expect(screen.getByRole("button", { name: "메뉴 열기" }).getAttribute("aria-expanded")).toBe("false");
  });

  it("closes after a menu entry is chosen", async () => {
    shell();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "메뉴 열기" }));

    await user.click(within(drawer()).getByRole("link", { name: "문서 관리" }));

    expect(screen.getByRole("button", { name: "메뉴 열기" }).getAttribute("aria-expanded")).toBe("false");
  });

  it("closes after a past conversation is chosen, so the page is not left inert", async () => {
    shell();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "메뉴 열기" }));

    await user.click(await within(drawer()).findByRole("link", { name: "발주 전에 어떤 승인이 필요한가요?" }));

    expect(screen.getByRole("button", { name: "메뉴 열기" }).getAttribute("aria-expanded")).toBe("false");
    expect(document.querySelector("[data-shell=main]")?.hasAttribute("inert")).toBe(false);
  });

  it("opens from the rail's expand button and gives focus back to it when closed", async () => {
    shell();
    const user = userEvent.setup();
    const expand = screen.getByRole("button", { name: "사이드바 펼치기" });

    await user.click(expand);
    expect(expand.getAttribute("aria-expanded")).toBe("true");
    await user.click(within(drawer()).getByRole("button", { name: "메뉴 닫기" }));

    expect(document.activeElement).toBe(expand);
  });

  it("closes itself when the window grows to 1280px, where the full sidebar takes over", async () => {
    shell();
    await userEvent.click(screen.getByRole("button", { name: "메뉴 열기" }));
    expect(screen.getByRole("button", { name: "메뉴 열기" }).getAttribute("aria-expanded")).toBe("true");

    wide = true;
    act(() => listeners.forEach((listener) => listener({ matches: true })));

    await waitFor(() => expect(screen.getByRole("button", { name: "메뉴 열기" }).getAttribute("aria-expanded")).toBe("false"));
  });

  it("is a 56px top bar with a title slot and a 새 대화 button", () => {
    const { container } = shell({ topbarTitle: "발주 전에 어떤 승인이 필요한가요?" });
    const topbar = container.querySelector("[data-shell=topbar]") as HTMLElement;

    expect(topbar.className).toContain("min-h-topbar-height");
    expect(within(topbar).getByText("발주 전에 어떤 승인이 필요한가요?")).toBeTruthy();
    expect(within(topbar).getByRole("link", { name: "새 대화" })).toBeTruthy();
  });
});

describe("explorer layout (DR31): rail + 280 tree slot, not the sidebar", () => {
  it("keeps the rail at every width from 768px and leaves an empty tree slot for the explorer issue", () => {
    const { container } = shell({ variant: "explorer" });

    const rail = container.querySelector("[data-shell=rail]") as HTMLElement;
    const sidebar = container.querySelector("[data-shell=sidebar]");
    const slot = container.querySelector("[data-slot=explorer-tree]") as HTMLElement;
    expect(sidebar).toBeNull();
    expect(rail.className).toContain("md:flex");
    expect(rail.className).not.toContain("max-xl");
    expect(slot.className).toContain("md:block");
    expect(slot.className).toContain("w-tree-collapsed-width");
    expect(slot.className).toContain("xl:w-tree-width");
    expect(slot.childElementCount).toBe(0);
  });

  it("renders whatever the next issue puts into the tree slot", () => {
    shell({ variant: "explorer", treeSlot: <p>트리 자리</p> });

    expect(screen.getByText("트리 자리")).toBeTruthy();
  });

  it("still reaches the sidebar from the rail's expand button, and does not close it at 1280px", async () => {
    shell({ variant: "explorer" });
    await userEvent.click(screen.getByRole("button", { name: "사이드바 펼치기" }));

    wide = true;
    act(() => listeners.forEach((listener) => listener({ matches: true })));

    expect(screen.getByRole("button", { name: "사이드바 펼치기" }).getAttribute("aria-expanded")).toBe("true");
  });

  it("has no tree slot in the chat layout", () => {
    const { container } = shell();

    expect(container.querySelector("[data-slot=explorer-tree]")).toBeNull();
  });
});

describe("AppShell 오른쪽 자리(출처 패널, DR21)", () => {
  it("puts the side slot after main inside the shell row, so the panel sits beside the conversation and behind the skip link", () => {
    shell({ aside: <aside aria-label="출처 패널">패널</aside> });

    const main = screen.getByRole("main");
    const side = screen.getByRole("complementary", { name: "출처 패널" });
    expect(main.nextElementSibling).toBe(side);
    expect(side.parentElement?.hasAttribute("data-shell-root")).toBe(true);
    expect(main.parentElement).toBe(side.parentElement);
  });
});
