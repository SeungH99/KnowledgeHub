import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { ExplorerFrame } from "./explorer-frame";
import { ExplorerMain } from "./explorer-main";
import { ExplorerProvider } from "./use-explorer";
import { FakeServer, ORG, seededServer } from "./test-support";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => `/o/${ORG}/documents`, useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;
let width: number;
let listeners: Array<() => void>;

function mount(role: Organization["role"] = "ADMIN") {
  server.role = role;
  server.install();
  const org: Organization = { id: ORG, name: "새봄유통", role, admin_scope: role === "ADMIN" ? "ORG_ALL" : null };
  const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
  return render(
    <OrgContext.Provider value={{ org, session }}>
      <ExplorerProvider>
        <ExplorerFrame session={session} org={org} onSignOut={async () => undefined} onSwitchDemo={async () => undefined}>
          <ExplorerMain />
        </ExplorerFrame>
      </ExplorerProvider>
    </OrgContext.Provider>,
  );
}

const resize = (next: number) =>
  act(() => {
    width = next;
    listeners.forEach((listener) => listener());
  });

beforeEach(() => {
  server = seededServer();
  width = 1440;
  listeners = [];
  vi.stubGlobal("matchMedia", (query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0);
    return {
      media: query,
      get matches() {
        return width >= min;
      },
      addEventListener: (_: string, listener: () => void) => listeners.push(listener),
      removeEventListener: (_: string, listener: () => void) => {
        listeners = listeners.filter((item) => item !== listener);
      },
    };
  });
});
afterEach(() => vi.unstubAllGlobals());

const drawerIsOpen = () => screen.getByRole("dialog", { name: "폴더", hidden: true }).getAttribute("data-open") === "true";
const slot = () => document.querySelector("[data-slot=explorer-tree]") as HTMLElement;

describe("explorer layout across widths (DR31, DR47, 세부 확정 15)", () => {
  it(">=1280: rail 64 + tree 280 with the tree and its header in the slot; collapse makes it 56 with a folder button and back", async () => {
    const user = userEvent.setup();
    mount();
    await within(slot()).findByRole("tree", { name: "폴더" });
    expect(slot().className).toContain("xl:w-tree-width");
    expect(within(slot()).getByRole("button", { name: "새로 만들기" })).toBeTruthy();
    await user.click(within(slot()).getByRole("button", { name: "폴더 트리 접기" }));
    expect(slot().className).toContain("xl:w-tree-collapsed-width");
    expect(within(slot()).queryByRole("tree")).toBeNull();
    await user.click(within(slot()).getByRole("button", { name: "폴더 트리 펼치기" }));
    expect(within(slot()).getByRole("tree", { name: "폴더" })).toBeTruthy();
  });

  it("768-1279: a 56px folder button opens the tree as a drawer over the list, choosing a folder closes it and gives the focus back to the button", async () => {
    const user = userEvent.setup();
    resize(1000);
    mount();
    const opener = await within(slot()).findByRole("button", { name: "폴더 트리 열기" });
    expect(within(slot()).queryByRole("tree")).toBeNull();
    await user.click(opener);
    const drawer = await screen.findByRole("dialog", { name: "폴더" });
    expect(drawer.getAttribute("aria-modal")).toBe("true");
    expect(drawer.className).toContain("w-tree-width");
    expect(within(drawer).getByRole("button", { name: "새로 만들기" })).toBeTruthy();
    const tree = await within(drawer).findByRole("tree", { name: "폴더" });
    within(tree).getByRole("treeitem", { name: "구매 규정" }).focus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(drawerIsOpen()).toBe(false));
    expect(document.activeElement).toBe(opener);
    expect((await screen.findByRole("heading", { level: 1, name: "구매 규정" })).textContent).toBe("구매 규정");
  });

  it("the tree drawer starts beside the rail (x = rail width): the rail stays outside the scrim and is not inert (review 12)", async () => {
    const user = userEvent.setup();
    resize(1000);
    mount();
    await user.click(await within(slot()).findByRole("button", { name: "폴더 트리 열기" }));
    const drawer = await screen.findByRole("dialog", { name: "폴더" });
    expect(drawer.parentElement?.className).toContain("left-rail-width");
    expect(document.querySelector("[data-shell=rail]")?.closest("[inert]")).toBeNull();
    expect(document.querySelector("[data-shell=main]")?.closest("[inert]")).toBeTruthy();
  });

  it("closes the drawer and shows the expanded tree when widened to 1280 or more while it is open", async () => {
    const user = userEvent.setup();
    resize(1000);
    mount();
    await user.click(await within(slot()).findByRole("button", { name: "폴더 트리 열기" }));
    await screen.findByRole("dialog", { name: "폴더" });
    resize(1400);
    await waitFor(() => expect(within(slot()).getByRole("tree", { name: "폴더" })).toBeTruthy());
    expect(screen.queryByRole("dialog", { name: "폴더" })).toBeNull();
  });

  it("closes the drawer when a new-name field is opened from its [새로 만들기] menu", async () => {
    const user = userEvent.setup();
    resize(1000);
    mount();
    await user.click(await within(slot()).findByRole("button", { name: "폴더 트리 열기" }));
    const drawer = await screen.findByRole("dialog", { name: "폴더" });
    await user.click(within(drawer).getByRole("button", { name: "새로 만들기" }));
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: /폴더/ }));
    await waitFor(() => expect(drawerIsOpen()).toBe(false));
    expect(await screen.findByRole("textbox", { name: "새 폴더 이름" })).toBeTruthy();
  });

  it("<768: the top bar shows menu, back and the current folder; the tree lives in the menu drawer; back goes to the parent folder", async () => {
    const user = userEvent.setup();
    resize(600);
    mount();
    expect(slot().childElementCount).toBe(0);
    const bar = await screen.findByRole("banner");
    await waitFor(() => expect(within(bar).getByText("새봄유통")).toBeTruthy());
    const back = within(bar).getByRole("button", { name: "상위 폴더 없음" }) as HTMLButtonElement;
    expect(back.disabled).toBe(true);
    await user.click(within(bar).getByRole("button", { name: "메뉴 열기" }));
    const drawer = screen.getByRole("dialog", { name: "메뉴" });
    const tree = await within(drawer).findByRole("tree", { name: "폴더" });
    // SB 8, 9: 메뉴 항목이 먼저, 그 아래 폴더 트리.
    const menuLink = within(drawer).getByRole("link", { name: "문서 관리" });
    expect(menuLink.compareDocumentPosition(tree) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    within(tree).getByRole("treeitem", { name: "구매 규정" }).focus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(within(bar).getByText("구매 규정")).toBeTruthy());
    expect(screen.getByRole("dialog", { name: "메뉴", hidden: true }).getAttribute("data-open")).toBe("false");
    const enabled = within(bar).getByRole("button", { name: "상위 폴더로" }) as HTMLButtonElement;
    expect(enabled.disabled).toBe(false);
    await user.click(enabled);
    await waitFor(() => expect(within(bar).getByText("새봄유통")).toBeTruthy());
  });

  it("a reader gets the tree without write controls at every width", async () => {
    mount("MEMBER");
    await within(slot()).findByRole("tree", { name: "폴더" });
    expect(within(slot()).queryByRole("button", { name: "새로 만들기" })).toBeNull();
    expect(within(slot()).queryByRole("button", { name: "올리기" })).toBeNull();
  });
});

describe("focus after a confirmed action when the tree is not on screen (review 5)", () => {
  const h1 = () => screen.getByRole("heading", { level: 1 });

  it("goes to the heading, not into a closed drawer, after deleting a folder from a list row at 768-1279", async () => {
    const user = userEvent.setup();
    resize(1000);
    mount();
    await screen.findByRole("table", { name: /새봄유통/ });
    await user.click(screen.getByRole("button", { name: "빈 폴더 작업" }));
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "지우기" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "폴더 지우기" }));
    await waitFor(() => expect(screen.queryByRole("row", { name: /빈 폴더/ })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(h1()));
  });

  it("goes to the heading after moving a folder from a list row at 768-1279", async () => {
    const user = userEvent.setup();
    resize(1000);
    mount();
    await screen.findByRole("table", { name: /새봄유통/ });
    await user.click(screen.getByRole("button", { name: "영업 매뉴얼 작업" }));
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "옮기기..." }));
    const dialog = await screen.findByRole("dialog", { name: /옮길 폴더 고르기/ });
    const picker = within(dialog).getByRole("tree", { name: "옮길 폴더" });
    within(picker).getByRole("treeitem", { name: "구매 규정" }).focus();
    await user.keyboard("{Enter}");
    await user.click(within(dialog).getByRole("button", { name: "여기로 옮기기" }));
    await waitFor(() => expect(screen.queryByRole("row", { name: /영업 매뉴얼/ })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(h1()));
  });

  it("goes to the heading when a new-name field opened from the drawer is cancelled", async () => {
    const user = userEvent.setup();
    resize(1000);
    mount();
    await user.click(await within(slot()).findByRole("button", { name: "폴더 트리 열기" }));
    const drawer = await screen.findByRole("dialog", { name: "폴더" });
    await user.click(within(drawer).getByRole("button", { name: "새로 만들기" }));
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: /폴더/ }));
    await screen.findByRole("textbox", { name: "새 폴더 이름" });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("textbox", { name: "새 폴더 이름" })).toBeNull());
    expect(document.activeElement).toBe(h1());
  });

  it("still goes to the tree row when the tree is on screen (>=1280)", async () => {
    const user = userEvent.setup();
    mount();
    const tree = await within(slot()).findByRole("tree", { name: "폴더" });
    await screen.findByRole("table", { name: /새봄유통/ });
    await user.click(screen.getByRole("button", { name: "빈 폴더 작업" }));
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "지우기" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "폴더 지우기" }));
    await waitFor(() => expect(document.activeElement).toBe(within(tree).getByRole("treeitem", { name: "새봄유통" })));
  });
});
