import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { registerLeaveGuard } from "@/lib/leave-guard";
import { ExplorerFrame } from "./explorer-frame";
import { ExplorerScreen } from "./explorer-screen";
import { FakeServer, ORG, seededServer } from "./test-support";
import { ExplorerProvider } from "./use-explorer";

// 탐색기가 편집기로 이어 주는 곳(KH-S04 -> KH-S09): 행 메뉴 "편집", 닫은 뒤 그 문서 행으로 돌아옴, 편집기 틀 안의 트리.
const push = vi.fn();
const replace = vi.fn();
let query = "";
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace }), usePathname: () => `/o/${ORG}/documents`, useSearchParams: () => new URLSearchParams(query) }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;

function mount(children: React.ReactNode, editor = false) {
  server.install();
  const org: Organization = { id: ORG, name: "새봄유통", role: "ADMIN", admin_scope: "ORG_ALL" };
  const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
  return render(
    <OrgContext.Provider value={{ org, session }}>
      <ExplorerProvider editor={editor}>{children}</ExplorerProvider>
    </OrgContext.Provider>,
  );
}

beforeEach(() => {
  push.mockReset();
  replace.mockReset();
  query = "";
  server = seededServer();
  vi.stubGlobal("matchMedia", (media: string) => ({ media, matches: true, addEventListener() {}, removeEventListener() {} }));
});
afterEach(() => vi.unstubAllGlobals());

async function rowMenu(name: RegExp) {
  const user = userEvent.setup();
  await screen.findByRole("table", { name: /구매 규정/ });
  const row = await screen.findByRole("row", { name });
  await user.click(within(row).getByRole("button", { name: /작업/ }));
  return { user, menu: screen.getByRole("menu") };
}

describe("row menu: 편집", () => {
  beforeEach(() => {
    query = "folder=purchase";
  });

  it("offers 편집 for a markdown or text document the admin manages, and opens the editor", async () => {
    mount(<ExplorerScreen />);
    const { user, menu } = await rowMenu(/구매 용어집\.md/);
    expect(within(menu).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["편집", "상세"]);
    await user.click(within(menu).getByRole("menuitem", { name: "편집" }));
    expect(push).toHaveBeenCalledWith(`/o/${ORG}/documents/d2/edit`);
  });

  it("offers 편집 for a document that was never saved too", async () => {
    mount(<ExplorerScreen />);
    const { menu } = await rowMenu(/회의록 양식\.md/);
    expect(within(menu).getByRole("menuitem", { name: "편집" })).toBeTruthy();
  });

  it("does not offer 편집 for a PDF, which has no source editor", async () => {
    mount(<ExplorerScreen />);
    const { menu } = await rowMenu(/구매 승인 절차\.pdf/);
    expect(within(menu).queryByRole("menuitem", { name: "편집" })).toBeNull();
  });

  it("does not offer 편집 for a document that is waiting for its file", async () => {
    mount(<ExplorerScreen />);
    const { menu } = await rowMenu(/발주 체크리스트\.txt/);
    expect(within(menu).queryByRole("menuitem", { name: "편집" })).toBeNull();
  });
});

describe("coming back from the editor (?folder=...&row=...)", () => {
  it("opens the folder and puts the focus on that document's row", async () => {
    query = "folder=purchase&row=d2";
    mount(<ExplorerScreen />);
    const row = await screen.findByRole("row", { name: /구매 용어집\.md/ });
    await waitFor(() => expect(document.activeElement).toBe(row));
    await waitFor(() => expect(replace).toHaveBeenCalledWith(`/o/${ORG}/documents`));
  });

  it("keeps the old behaviour (focus on the folder title) without row", async () => {
    query = "folder=purchase";
    mount(<ExplorerScreen />);
    const title = await screen.findByRole("heading", { level: 1, name: "구매 규정" });
    await waitFor(() => expect(document.activeElement).toBe(title));
  });
});

describe("the tree inside the editor frame", () => {
  it("starts folded to the 56px folder button, opens the tree on request, and a chosen folder opens the explorer there", async () => {
    server.install();
    const org: Organization = { id: ORG, name: "새봄유통", role: "ADMIN", admin_scope: "ORG_ALL" };
    const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
    render(
      <OrgContext.Provider value={{ org, session }}>
        <ExplorerProvider editor>
          <ExplorerFrame session={session} org={org} editor onSignOut={async () => undefined} onSwitchDemo={async () => undefined}>
            <p>편집기 자리</p>
          </ExplorerFrame>
        </ExplorerProvider>
      </OrgContext.Provider>,
    );
    const user = userEvent.setup();
    expect(screen.queryByRole("tree")).toBeNull();
    await user.click(screen.getByRole("button", { name: "폴더 트리 펼치기" }));
    expect(screen.queryByRole("button", { name: "새로 만들기" })).toBeNull();
    expect(screen.queryByRole("button", { name: "올리기" })).toBeNull();
    (await screen.findByRole("treeitem", { name: "영업 매뉴얼" })).focus();
    await user.keyboard("{Enter}");
    expect(push).toHaveBeenCalledWith(`/o/${ORG}/documents?folder=sales`);
  });

  it("folds when the same frame goes from the explorer to the editor (same shell, route change) and opens again on the way back", async () => {
    server.install();
    const org: Organization = { id: ORG, name: "새봄유통", role: "ADMIN", admin_scope: "ORG_ALL" };
    const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
    const frame = (editor: boolean) => (
      <OrgContext.Provider value={{ org, session }}>
        <ExplorerProvider editor={editor}>
          <ExplorerFrame session={session} org={org} editor={editor} onSignOut={async () => undefined} onSwitchDemo={async () => undefined}>
            <p>본문</p>
          </ExplorerFrame>
        </ExplorerProvider>
      </OrgContext.Provider>
    );
    const view = render(frame(false));
    await screen.findByRole("tree");
    view.rerender(frame(true));
    await waitFor(() => expect(screen.queryByRole("tree")).toBeNull());
    view.rerender(frame(false));
    await screen.findByRole("tree");
  });

  it("in the editor frame a chosen folder goes through the leave guard first, and only goes when the guard lets it", async () => {
    server.install();
    const org: Organization = { id: ORG, name: "새봄유통", role: "ADMIN", admin_scope: "ORG_ALL" };
    const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
    const taken: Array<{ href: string; go: () => void }> = [];
    const unregister = registerLeaveGuard((href, go) => (taken.push({ href, go }), true));
    render(
      <OrgContext.Provider value={{ org, session }}>
        <ExplorerProvider editor>
          <ExplorerFrame session={session} org={org} editor onSignOut={async () => undefined} onSwitchDemo={async () => undefined}>
            <p>편집기 자리</p>
          </ExplorerFrame>
        </ExplorerProvider>
      </OrgContext.Provider>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "폴더 트리 펼치기" }));
    (await screen.findByRole("treeitem", { name: "영업 매뉴얼" })).focus();
    await user.keyboard("{Enter}");
    expect(push).not.toHaveBeenCalled();
    expect(taken.map((item) => item.href)).toEqual([`/o/${ORG}/documents?folder=sales`]);
    taken[0].go();
    expect(push).toHaveBeenCalledWith(`/o/${ORG}/documents?folder=sales`);
    unregister();
  });
});
