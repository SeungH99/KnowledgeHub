import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { ExplorerProvider } from "./use-explorer";
import { ExplorerScreen } from "./explorer-screen";
import { FakeServer, ORG, seededServer } from "./test-support";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => `/o/${ORG}/documents`, useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;

/** 폭에 맞춰 min-width 쿼리에 답한다(768 미만이면 한 줄 목록, 이상이면 표). */
function stubWidth(width: number) {
  vi.stubGlobal("matchMedia", (query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0);
    return { media: query, matches: width >= min, addEventListener() {}, removeEventListener() {} };
  });
}

function mount(role: Organization["role"] = "ADMIN", adminScope: Organization["admin_scope"] = "ORG_ALL", userId = "7") {
  server.role = role;
  server.adminScope = adminScope;
  server.install();
  const org: Organization = { id: ORG, name: "새봄유통", role, admin_scope: role === "ADMIN" ? adminScope : null };
  const session: Session = { user_id: userId, user: { display_name: "김서연" }, organizations: [org] };
  return render(
    <OrgContext.Provider value={{ org, session }}>
      <ExplorerProvider>
        <ExplorerScreen />
      </ExplorerProvider>
    </OrgContext.Provider>,
  );
}

beforeEach(() => {
  push.mockReset();
  server = seededServer();
  stubWidth(1440);
});
afterEach(() => vi.unstubAllGlobals());

const cellName = (row: HTMLElement) => within(row).getAllByRole("cell")[0].querySelector("[data-name]")?.textContent;
const treeItem = (name: string) => screen.getByRole("treeitem", { name });
const active = () => document.activeElement;
const writes = () => server.requests.filter((request) => request.method !== "GET");

async function ready() {
  await screen.findByRole("treeitem", { name: "새봄유통" });
  await screen.findByRole("table", { name: /새봄유통/ });
}

describe("loading and layout (DR31, DR32, DR40)", () => {
  it("shows skeletons first, then the root folder open with its folders in the list under a 5 column header", async () => {
    mount();
    expect(screen.getAllByTestId("tree-skeleton").length).toBeGreaterThan(0);
    await ready();
    expect(screen.getByRole("heading", { level: 1, name: "새봄유통" })).toBeTruthy();
    expect(within(treeItem("새봄유통")).getByRole("group")).toBeTruthy();
    const headers = screen.getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["이름", "검색 중", "새 버전", "열람 범위", "수정", "작업"]);
    const rows = screen.getAllByRole("row").slice(1).map((row) => cellName(row));
    expect(rows).toEqual(["구매 규정", "빈 폴더", "영업 매뉴얼"]);
  });

  it("lists folders first and documents after, with status columns for an admin", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("구매 규정").focus();
    await user.keyboard("{Enter}");
    await screen.findByRole("heading", { level: 1, name: "구매 규정" });
    const table = screen.getByRole("table");
    const names = within(table).getAllByRole("row").slice(1).map((row) => cellName(row));
    expect(names).toEqual(["승인 절차", "양식", "구매 승인 절차.pdf", "구매 용어집.md", "발주 체크리스트.txt", "회의록 양식.md"]);
    const row = (name: string) => within(table).getByRole("row", { name: new RegExp(name) });
    expect(row("구매 승인 절차").textContent).toContain("검색 중: v1");
    expect(row("구매 승인 절차").textContent).toContain("새 버전: v2 · 실패");
    expect(row("구매 승인 절차").textContent).toContain("구매팀");
    expect(row("구매 용어집").textContent).toContain("김하늘 편집 중");
    expect(within(table).getAllByRole("row")[1].textContent).toContain("조직 전체");
    expect(row("회의록 양식").textContent).toContain("저장 전");
    expect(row("발주 체크리스트").textContent).toContain("파일 대기");
    expect(active()).toBe(treeItem("구매 규정"));
  });

  it("shows the empty state for an admin and offers the 올리기 menu in it", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("빈 폴더").focus();
    await user.keyboard("{Enter}");
    await screen.findByText("이 폴더가 비어 있습니다.");
    expect(screen.getByText("파일이나 폴더를 끌어다 놓거나 새로 만들어 보세요.")).toBeTruthy();
    const buttons = screen.getAllByRole("button", { name: "올리기" });
    expect(buttons).toHaveLength(2);
    await user.click(buttons[1]);
    expect(screen.getByRole("menuitem", { name: "파일 올리기" })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "폴더 올리기" })).toBeTruthy();
  });

  it("shows a failed list in place with a retry while the tree stays", async () => {
    const user = userEvent.setup();
    server.fail("GET", "/documents/", () => new Response("{}", { status: 500 }));
    mount();
    await screen.findByText("목록을 불러오지 못했습니다.");
    expect(treeItem("새봄유통")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "다시 시도" }));
    await screen.findByRole("table", { name: /새봄유통/ });
  });

  it("shows a failed tree in place with a retry", async () => {
    const user = userEvent.setup();
    server.fail("GET", "/folders/", () => new Response("{}", { status: 500 }));
    mount();
    await screen.findByText("폴더를 불러오지 못했습니다.");
    await user.click(screen.getByRole("button", { name: "다시 시도" }));
    await screen.findByRole("treeitem", { name: "새봄유통" });
  });
});

describe("keyboard only: open, rename, move (completion condition, D5)", () => {
  it("opens a folder with Enter and keeps the focus in the tree", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    await user.tab(); // [새로 만들기]
    await user.tab(); // [올리기]
    await user.tab();
    expect(active()).toBe(treeItem("새봄유통"));
    await user.keyboard("{ArrowDown}{Enter}");
    await screen.findByRole("heading", { level: 1, name: "구매 규정" });
    expect(active()).toBe(treeItem("구매 규정"));
    expect(treeItem("구매 규정").getAttribute("aria-selected")).toBe("true");
    expect(screen.getAllByRole("treeitem", { selected: true })).toHaveLength(1);
  });

  it("renames with F2, sends one idempotent PATCH and puts the focus back on the renamed row", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("빈 폴더").focus();
    await user.keyboard("{F2}");
    const input = screen.getByRole("textbox", { name: "빈 폴더 이름 바꾸기" }) as HTMLInputElement;
    expect(active()).toBe(input);
    expect(input.selectionStart).toBe(0);
    expect(input.selectionEnd).toBe(input.value.length);
    await user.keyboard("보관함{Enter}");
    await waitFor(() => expect(treeItem("보관함")).toBeTruthy());
    expect(active()).toBe(treeItem("보관함"));
    expect(writes()).toHaveLength(1);
    expect(writes()[0]).toMatchObject({ method: "PATCH", path: `/organizations/${ORG}/folders/empty/`, body: { name: "보관함" } });
    expect(writes()[0].key).toMatch(/^[0-9a-f-]{36}$/);
    expect(screen.getByRole("status").textContent).toContain("보관함");
  });

  it("cancels a rename with Escape and returns to the row without a request", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("빈 폴더").focus();
    await user.keyboard("{F2}x{Escape}");
    expect(active()).toBe(treeItem("빈 폴더"));
    expect(writes()).toHaveLength(0);
  });

  it("shows a name conflict under the field and keeps the input; a retry uses a new key", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("빈 폴더").focus();
    await user.keyboard("{F2}{Control>}a{/Control}영업 매뉴얼{Enter}");
    const error = await screen.findByText("같은 이름의 폴더가 이미 있습니다.");
    expect(error.closest("[role=alert]")).toBeTruthy();
    expect(screen.getByRole("textbox", { name: "빈 폴더 이름 바꾸기" }).getAttribute("aria-invalid")).toBe("true");
    await user.keyboard("{Control>}a{/Control}보관함{Enter}");
    await waitFor(() => expect(treeItem("보관함")).toBeTruthy());
    expect(new Set(writes().map((request) => request.key)).size).toBe(2);
  });

  it("reuses the idempotency key after the connection failed and uses a new one after a 409", async () => {
    const user = userEvent.setup();
    server.fail("PATCH", "/folders/empty/", () => "network");
    mount();
    await ready();
    treeItem("빈 폴더").focus();
    await user.keyboard("{F2}{Control>}a{/Control}보관함{Enter}");
    await screen.findByText(/폴더 이름을 바꾸지 못했습니다|이름을 바꾸지 못했습니다/);
    expect(screen.getByText("인터넷 연결을 확인한 뒤 다시 시도해 주세요.")).toBeTruthy();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(treeItem("보관함")).toBeTruthy());
    const keys = writes().map((request) => request.key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("moves a folder from the row menu through the folder picker, focus ends on the moved row in its new place", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("영업 매뉴얼").focus();
    await user.keyboard("{Shift>}{F10}{/Shift}");
    const menu = screen.getByRole("menu", { name: "영업 매뉴얼 작업" });
    expect(within(menu).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["이름 바꾸기", "옮기기...", "이 폴더에 질문", "지우기"]);
    await user.keyboard("{ArrowDown}{Enter}");
    const dialog = await screen.findByRole("dialog", { name: "옮길 폴더 고르기 · 영업 매뉴얼" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    const picker = within(dialog).getByRole("tree", { name: "옮길 폴더" });
    expect(within(picker).getByRole("treeitem", { name: "영업 매뉴얼" }).getAttribute("aria-disabled")).toBe("true");
    expect(within(dialog).getByText("이 폴더 안으로는 옮길 수 없습니다.")).toBeTruthy();
    expect(within(picker).getByRole("treeitem", { name: "새봄유통" }).getAttribute("aria-disabled")).toBe("true");
    expect(within(dialog).getByText("지금 있는 폴더입니다.")).toBeTruthy();
    const confirm = within(dialog).getByRole("button", { name: "여기로 옮기기" }) as HTMLButtonElement;
    expect(confirm.disabled || confirm.getAttribute("aria-disabled") === "true").toBe(true);
    // 대화상자 첫 포커스는 제목, Tab으로 트리에 들어가 구매 규정을 고른다.
    await user.tab();
    expect(within(picker).getByRole("treeitem", { name: "새봄유통" })).toBe(active());
    await user.keyboard("{ArrowDown}{Enter}");
    expect(within(picker).getByRole("treeitem", { name: "구매 규정" }).getAttribute("aria-selected")).toBe("true");
    await user.tab();
    expect(active()).toBe(within(dialog).getByRole("button", { name: "취소" }));
    await user.tab();
    expect(active()).toBe(confirm);
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(writes()).toEqual([expect.objectContaining({ method: "POST", path: `/organizations/${ORG}/folders/sales/move/`, body: { new_parent_id: "purchase" } })]);
    const moved = within(treeItem("구매 규정")).getByRole("treeitem", { name: "영업 매뉴얼" });
    expect(active()).toBe(moved);
    expect(moved.getAttribute("aria-level")).toBe("3");
  });

  it("closes the move dialog with Escape and returns to the row that opened it", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("영업 매뉴얼").focus();
    await user.keyboard("{ContextMenu}{ArrowDown}{Enter}");
    await screen.findByRole("dialog");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(active()).toBe(treeItem("영업 매뉴얼"));
    expect(writes()).toHaveLength(0);
  });
});

describe("delete (FOLDER_NOT_EMPTY)", () => {
  async function openDelete(name: string) {
    const user = userEvent.setup();
    treeItem(name).focus();
    await user.keyboard("{ContextMenu}");
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "지우기" }));
    return user;
  }

  it("asks first, then deletes an empty folder and puts the focus on its parent row", async () => {
    mount();
    await ready();
    const user = await openDelete("빈 폴더");
    const dialog = await screen.findByRole("alertdialog", { name: '"빈 폴더" 폴더를 지울까요?' });
    expect(within(dialog).getByText("폴더가 바로 지워집니다. 화면에서 되돌릴 수 없습니다.")).toBeTruthy();
    expect(writes()).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "폴더 지우기" }));
    await waitFor(() => expect(screen.queryByRole("treeitem", { name: "빈 폴더" })).toBeNull());
    expect(active()).toBe(treeItem("새봄유통"));
    expect(writes()[0]).toMatchObject({ method: "DELETE", path: `/organizations/${ORG}/folders/empty/` });
  });

  it("explains a refusal with the counts from the 409 and returns the focus to the row on Escape", async () => {
    mount();
    await ready();
    const user = await openDelete("구매 규정");
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "폴더 지우기" }));
    const refusal = await screen.findByRole("alertdialog", { name: "폴더를 지울 수 없습니다" });
    expect(within(refusal).getByText("하위 폴더 2개와 문서 4개가 있습니다. 모두 옮기거나 지운 뒤 다시 시도해 주세요.")).toBeTruthy();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(treeItem("구매 규정")).toBeTruthy();
    expect(active()).toBe(treeItem("구매 규정"));
  });

  it("says a failed delete in an alert with the retry line", async () => {
    server.fail("DELETE", "/folders/", () => new Response("{}", { status: 500 }));
    mount();
    await ready();
    const user = await openDelete("빈 폴더");
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "폴더 지우기" }));
    expect(await screen.findByText("폴더를 지우지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("잠시 뒤 다시 시도해 주세요.")).toBeTruthy();
  });
});

describe("new menu and inline names (DR38)", () => {
  async function openNew(item: string) {
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "새로 만들기" }));
    const menu = screen.getByRole("menu", { name: "새로 만들기" });
    await user.click(within(menu).getByRole("menuitem", { name: new RegExp(item) }));
    return user;
  }

  it("lists a folder item and one item per creatable format with its edit grade, from the format table", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    await user.click(screen.getByRole("button", { name: "새로 만들기" }));
    const items = within(screen.getByRole("menu", { name: "새로 만들기" })).getAllByRole("menuitem").map((item) => item.textContent);
    expect(items).toEqual(["폴더", "마크다운원문 편집", "텍스트원문 편집"]);
  });

  it("creates a folder in the current folder, then focuses its row; a conflict stays under the field", async () => {
    mount();
    await ready();
    const user = await openNew("폴더");
    const input = screen.getByRole("textbox", { name: "새 폴더 이름" }) as HTMLInputElement;
    expect(active()).toBe(input);
    await user.keyboard("{Control>}a{/Control}영업 매뉴얼{Enter}");
    expect(await screen.findByText("같은 이름의 폴더가 이미 있습니다.")).toBeTruthy();
    await user.keyboard("{Control>}a{/Control}계약{Enter}");
    await waitFor(() => expect(screen.queryByRole("textbox", { name: "새 폴더 이름" })).toBeNull());
    expect(writes().at(-1)).toMatchObject({ method: "POST", path: `/organizations/${ORG}/folders/`, body: { parent_id: "root", name: "계약" } });
    const row = screen.getByRole("row", { name: /계약/ });
    expect(active()).toBe(row);
    expect(treeItem("계약")).toBeTruthy();
  });

  it("cancels the inline name with Escape without a request and returns to the new menu button", async () => {
    mount();
    await ready();
    const user = await openNew("폴더");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("textbox", { name: "새 폴더 이름" })).toBeNull();
    expect(active()).toBe(screen.getByRole("button", { name: "새로 만들기" }));
    expect(writes()).toHaveLength(0);
  });

  it("selects the base name, refuses a format the table does not list and then creates a saved-before row", async () => {
    mount();
    await ready();
    const user = await openNew("마크다운");
    const input = screen.getByRole("textbox", { name: "새 문서 이름" }) as HTMLInputElement;
    expect(input.value).toBe("새 문서.md");
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, 4]);
    await user.keyboard("{Control>}a{/Control}표준.pdf{Enter}");
    expect(await screen.findByText(".md, .txt 형식만 만들 수 있습니다.")).toBeTruthy();
    await user.keyboard("{Control>}a{/Control}  {Enter}");
    expect(await screen.findByText("이름을 입력해 주세요.")).toBeTruthy();
    expect(writes()).toHaveLength(0);
    await user.keyboard("{Control>}a{/Control}표준.md{Enter}");
    await waitFor(() => expect(screen.queryByRole("textbox", { name: "새 문서 이름" })).toBeNull());
    expect(writes()[0]).toMatchObject({ method: "POST", path: `/organizations/${ORG}/folders/root/documents/`, body: { title: "표준.md", format: "md" } });
    const row = screen.getByRole("row", { name: /표준\.md/ });
    expect(row.textContent).toContain("저장 전");
    expect(active()).toBe(row);
    // 이름을 확정하면 편집기가 열린다(DR38).
    expect(push).toHaveBeenCalledWith(expect.stringMatching(new RegExp(`^/o/${ORG}/documents/doc-\\d+/edit$`)));
  });

  it("refuses a slash and a control character without removing it silently", async () => {
    mount();
    await ready();
    const user = await openNew("폴더");
    await user.keyboard("{Control>}a{/Control}가/나{Enter}");
    expect(await screen.findByText("이름에 / 기호는 쓸 수 없습니다.")).toBeTruthy();
    expect((screen.getByRole("textbox", { name: "새 폴더 이름" }) as HTMLInputElement).value).toBe("가/나");
    expect(writes()).toHaveLength(0);
  });
});

describe("roles (KH01 on screen)", () => {
  it("MEMBER sees only what the API returns, two columns, no write controls and a read-only menu", async () => {
    server.folders = server.folders.filter((folder) => folder.id !== "empty");
    const user = userEvent.setup();
    mount("MEMBER", null);
    await ready();
    expect(screen.queryByRole("button", { name: "새로 만들기" })).toBeNull();
    expect(screen.queryByRole("button", { name: "올리기" })).toBeNull();
    expect(screen.getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["이름", "수정", "작업"]);
    treeItem("구매 규정").focus();
    await user.keyboard("{F2}");
    expect(screen.queryByRole("textbox")).toBeNull();
    await user.keyboard("{ContextMenu}");
    expect(within(screen.getByRole("menu")).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["열기", "이 폴더에 질문"]);
    const all = document.body.textContent ?? "";
    expect(all).not.toContain("빈 폴더");
  });

  it("MEMBER with no documents sees the plain empty line", async () => {
    server.folders = [{ id: "root", parent: null, name: "새봄유통" }];
    mount("DEMO", null);
    await screen.findByText("아직 볼 수 있는 문서가 없습니다.");
  });

  it("a reader who can see no folder at all (the API returns no root) sees the empty line, not a skeleton", async () => {
    server.folders = [];
    mount("MEMBER", null);
    await screen.findByText("아직 볼 수 있는 문서가 없습니다.");
    expect(screen.queryByTestId("tree-skeleton")).toBeNull();
    expect(screen.queryByRole("tree")).toBeNull();
  });

  it("a DEPARTMENT admin renames only folders they created, cannot move or delete, and the root has no menu", async () => {
    const user = userEvent.setup();
    mount("ADMIN", "DEPARTMENT", "7");
    await ready();
    treeItem("구매 규정").focus();
    await user.keyboard("{ContextMenu}");
    expect(within(screen.getByRole("menu")).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["이름 바꾸기", "이 폴더에 질문"]);
    await user.keyboard("{Escape}");
    treeItem("영업 매뉴얼").focus();
    await user.keyboard("{ContextMenu}");
    expect(within(screen.getByRole("menu")).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["이 폴더에 질문"]);
    await user.keyboard("{Escape}{F2}");
    expect(screen.queryByRole("textbox")).toBeNull();
    treeItem("새봄유통").focus();
    await user.keyboard("{ContextMenu}");
    expect(within(screen.getByRole("menu")).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["이 폴더에 질문"]);
  });

  it("an admin without any scope reads only and sees no write controls", async () => {
    mount("ADMIN", null);
    await ready();
    expect(screen.queryByRole("button", { name: "새로 만들기" })).toBeNull();
  });

  it("an admin gets no detail link (KH-S05) or actions on a document outside their management scope, only the read-only document screen", async () => {
    server.documents = [{ id: "x", title: "남의 문서.md", format: "md", folder_id: "root", updated_at: "2026-12-01T00:00:00Z", can_manage: false } as never];
    server.role = "ADMIN";
    mount("ADMIN", "DEPARTMENT");
    await ready();
    const row = await screen.findByRole("row", { name: /남의 문서/ });
    expect(within(row).getByRole("link").getAttribute("href")).toBe(`/o/${ORG}/view/x`);
    expect(within(row).queryByRole("button")).toBeNull();
  });
});

describe("ask in folder and sorting", () => {
  it("goes to the ask screen with the folder id from the heading button and from the row menu", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("구매 규정").focus();
    await user.keyboard("{Enter}");
    await screen.findByRole("heading", { level: 1, name: "구매 규정" });
    await user.click(screen.getByRole("button", { name: "이 폴더에 질문" }));
    expect(push).toHaveBeenLastCalledWith(`/o/${ORG}/ask?folder=purchase`);
    treeItem("영업 매뉴얼").focus();
    await user.keyboard("{ContextMenu}");
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "이 폴더에 질문" }));
    expect(push).toHaveBeenLastCalledWith(`/o/${ORG}/ask?folder=sales`);
  });

  it("sorts by name and by modified time with aria-sort on the header", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("구매 규정").focus();
    await user.keyboard("{Enter}");
    await screen.findByRole("heading", { level: 1, name: "구매 규정" });
    const name = screen.getByRole("columnheader", { name: /이름/ });
    expect(name.getAttribute("aria-sort")).toBe("ascending");
    await user.click(within(name).getByRole("button"));
    expect(name.getAttribute("aria-sort")).toBe("descending");
    const first = () => within(screen.getByRole("table")).getAllByRole("row")[1].textContent;
    expect(first()).toContain("양식");
    const updated = screen.getByRole("columnheader", { name: /수정/ });
    expect(updated.getAttribute("aria-sort")).toBe("none");
    await user.click(within(updated).getByRole("button"));
    expect(updated.getAttribute("aria-sort")).toBe("descending");
    expect(name.getAttribute("aria-sort")).toBe("none");
  });
});

describe("lazy loading", () => {
  it("loads the children of a folder only when it is expanded", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    expect(server.requests.some((request) => request.path.includes("parent_id=purchase"))).toBe(false);
    treeItem("구매 규정").focus();
    await user.keyboard("{ArrowRight}");
    await waitFor(() => expect(within(treeItem("구매 규정")).getByRole("treeitem", { name: "승인 절차" })).toBeTruthy());
    expect(server.requests.filter((request) => request.path.includes("parent_id=purchase"))).toHaveLength(1);
  });
});

describe("review fixes: inline names, stale answers, closed dialogs", () => {
  async function pickNew(user: ReturnType<typeof userEvent.setup>, item: string) {
    await user.click(screen.getByRole("button", { name: "새로 만들기" }));
    await user.click(within(screen.getByRole("menu", { name: "새로 만들기" })).getByRole("menuitem", { name: new RegExp(item) }));
  }

  it("switching the new-menu item while a name field is open starts a fresh field with the new default name", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    await pickNew(user, "폴더");
    expect((screen.getByRole("textbox", { name: "새 폴더 이름" }) as HTMLInputElement).value).toBe("새 폴더");
    await pickNew(user, "마크다운");
    const input = screen.getByRole("textbox", { name: "새 문서 이름" }) as HTMLInputElement;
    expect(input.value).toBe("새 문서.md");
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, 4]);
    await user.keyboard("{Enter}");
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]).toMatchObject({ path: `/organizations/${ORG}/folders/root/documents/`, body: { title: "새 문서.md", format: "md" } });
  });

  it("a document created in folder A does not appear in folder B when the user moved on before the answer came", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    const release = server.hold("POST", "/documents/");
    await pickNew(user, "마크다운");
    await user.keyboard("{Control>}a{/Control}늦은 문서.md{Enter}");
    treeItem("구매 규정").focus();
    await user.keyboard("{Enter}");
    await screen.findByRole("heading", { level: 1, name: "구매 규정" });
    release();
    await waitFor(() => expect(writes()).toHaveLength(1));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("row", { name: /늦은 문서/ })).toBeNull();
    expect(active()).toBe(treeItem("구매 규정"));
  });

  it("a delete refusal that arrives after the user closed the confirm dialog does not pop a dialog back", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    const release = server.hold("DELETE", "/folders/");
    treeItem("구매 규정").focus();
    await user.keyboard("{ContextMenu}");
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "지우기" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "폴더 지우기" }));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    release();
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("a move failure that arrives after the user closed the move dialog does not pop it back", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    treeItem("영업 매뉴얼").focus();
    await user.keyboard("{ContextMenu}{ArrowDown}{Enter}");
    const dialog = await screen.findByRole("dialog", { name: /옮길 폴더 고르기/ });
    const picker = within(dialog).getByRole("tree", { name: "옮길 폴더" });
    within(picker).getByRole("treeitem", { name: "구매 규정" }).focus();
    await user.keyboard("{Enter}");
    const release = server.hold("POST", "/move/");
    server.fail("POST", "/move/", () => new Response("{}", { status: 500 }));
    await user.click(within(dialog).getByRole("button", { name: "여기로 옮기기" }));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    release();
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("Escape while a rename is being sent does not close the field, so the answer cannot land on a closed field", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    const release = server.hold("PATCH", "/folders/");
    treeItem("빈 폴더").focus();
    await user.keyboard("{F2}{Control>}a{/Control}보관함{Enter}");
    await user.keyboard("{Escape}");
    expect(screen.getByRole("textbox", { name: "빈 폴더 이름 바꾸기" })).toBeTruthy();
    release();
    await waitFor(() => expect(treeItem("보관함")).toBeTruthy());
    await waitFor(() => expect(active()).toBe(treeItem("보관함")));
  });

  it("an admin without a management scope gets the reader empty line, not the 'create something' line", async () => {
    server.folders = [{ id: "root", parent: null, name: "새봄유통" }];
    mount("ADMIN", null);
    await screen.findByText("아직 볼 수 있는 문서가 없습니다.");
    expect(screen.queryByText("이 폴더가 비어 있습니다.")).toBeNull();
  });
});

describe("menu triggers toggle (review 7)", () => {
  it("clicking [새로 만들기] while its menu is open closes it instead of reopening it", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    const button = screen.getByRole("button", { name: "새로 만들기" });
    await user.click(button);
    expect(screen.getByRole("menu", { name: "새로 만들기" })).toBeTruthy();
    await user.click(button);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("clicking a list row's [⋯] while its menu is open closes it", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    const button = screen.getByRole("button", { name: "빈 폴더 작업" });
    await user.click(button);
    expect(screen.getByRole("menu", { name: "빈 폴더 작업" })).toBeTruthy();
    await user.click(button);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("clicking another row's [⋯] moves the menu to that row", async () => {
    const user = userEvent.setup();
    mount();
    await ready();
    await user.click(screen.getByRole("button", { name: "빈 폴더 작업" }));
    await user.click(screen.getByRole("button", { name: "영업 매뉴얼 작업" }));
    expect(screen.getAllByRole("menu")).toHaveLength(1);
    expect(screen.getByRole("menu", { name: "영업 매뉴얼 작업" })).toBeTruthy();
  });
});

describe("one-line rows below 768px (review 10, 11; DR47, SB-KH-S04-900-390 6)", () => {
  async function openPurchase() {
    const user = userEvent.setup();
    treeItem("구매 규정").focus();
    await user.keyboard("{Enter}");
    await screen.findByRole("heading", { level: 1, name: "구매 규정" });
    return user;
  }

  it("an admin gets a list without column headers: folders show a name, documents show the name with the two status lines under it", async () => {
    stubWidth(390);
    mount();
    await ready390();
    await openPurchase();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryAllByRole("columnheader")).toHaveLength(0);
    const list = screen.getByRole("list", { name: /구매 규정 안의 폴더와 문서/ });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((item) => item.querySelector("[data-name]")?.textContent)).toEqual(["승인 절차", "양식", "구매 승인 절차.pdf", "구매 용어집.md", "발주 체크리스트.txt", "회의록 양식.md"]);
    const pdf = items[2];
    expect(pdf.textContent).toContain("검색 중: v1");
    expect(pdf.textContent).toContain("새 버전: v2 · 실패");
    expect(within(pdf).queryByText("조직 전체")).toBeNull();
    expect(items[0].textContent).not.toContain("검색 중");
    expect(within(items[0]).getByRole("button", { name: "승인 절차 작업" })).toBeTruthy();
  });

  it("a folder row is one press target (the name button spans the row) and opens the folder", async () => {
    stubWidth(390);
    mount();
    await ready390();
    const user = await openPurchase();
    const row = within(screen.getByRole("list", { name: /구매 규정 안의/ })).getAllByRole("listitem")[0];
    const open = within(row).getByRole("button", { name: "승인 절차" });
    expect(open.className).toContain("flex-1");
    expect(open.className).toContain("min-h-touch-target");
    await user.click(open);
    await screen.findByRole("heading", { level: 1, name: "승인 절차" });
  });

  it("a reader's rows show the name and the modified line only", async () => {
    stubWidth(390);
    mount("MEMBER", null);
    await ready390();
    await openPurchase();
    const items = within(screen.getByRole("list", { name: /구매 규정 안의/ })).getAllByRole("listitem");
    const doc = items.find((item) => item.textContent?.includes("구매 용어집.md")) as HTMLElement;
    expect(doc.querySelector("time")).toBeTruthy();
    expect(doc.textContent).not.toContain("검색 중");
    expect(doc.textContent).not.toContain("저장 전");
  });

  it("[이 폴더에 질문] is a full-width button under the heading at 390 and keeps its place beside the heading from 768", async () => {
    stubWidth(390);
    mount();
    await ready390();
    const ask = screen.getByRole("button", { name: "이 폴더에 질문" });
    expect(ask.className).toContain("w-full");
    expect(ask.className).toContain("md:w-auto");
  });
});

async function ready390() {
  await screen.findByRole("treeitem", { name: "새봄유통" });
  await screen.findByRole("list", { name: /새봄유통 안의/ });
}
