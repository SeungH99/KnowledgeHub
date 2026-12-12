import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { ExplorerScreen } from "./explorer-screen";
import { FakeServer, ORG, seededServer } from "./test-support";
import { advanceJobs } from "./test-support-upload";
import { ExplorerProvider } from "./use-explorer";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => `/o/${ORG}/documents`, useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;

function stubWidth(width: number) {
  vi.stubGlobal("matchMedia", (query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0);
    return { media: query, matches: width >= min, addEventListener() {}, removeEventListener() {} };
  });
}

function mount(role: Organization["role"] = "ADMIN") {
  server.role = role;
  server.install();
  const org: Organization = { id: ORG, name: "새봄유통", role, admin_scope: role === "ADMIN" ? "ORG_ALL" : null };
  const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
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
  sessionStorage.clear();
  server = seededServer();
  stubWidth(1440);
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const tick = () => act(async () => void vi.advanceTimersByTime(5000));
async function openFolder() {
  await screen.findByRole("treeitem", { name: "새봄유통" });
  (await screen.findByRole("treeitem", { name: "구매 규정" })).focus();
  await userEvent.keyboard("{Enter}");
}
async function openPurchase() {
  await openFolder();
  await screen.findByRole("heading", { level: 1, name: "구매 규정" });
  await screen.findByText("구매 승인 절차.pdf");
}
const rowOf = (name: string) => screen.getByText(name).closest("tr") as HTMLElement;

describe("document rows for an admin (DR32, DR48)", () => {
  it("links the name of a manageable document to its detail and gives it an actions menu with 상세", async () => {
    mount();
    await openPurchase();

    const link = within(rowOf("구매 승인 절차.pdf")).getByRole("link", { name: "구매 승인 절차.pdf" });
    expect(link.getAttribute("href")).toBe(`/o/${ORG}/documents/d1`);

    await userEvent.click(within(rowOf("구매 승인 절차.pdf")).getByRole("button", { name: "구매 승인 절차.pdf 작업" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "상세" }));
    expect(push).toHaveBeenCalledWith(`/o/${ORG}/documents/d1`);
  });

  it("opens a document the admin cannot manage in the read-only document screen (KH-S10), with no actions menu", async () => {
    server.documents.push({ id: "ro", title: "공유 안내.md", format: "md", folder_id: "purchase", updated_at: "2026-12-09T00:00:00Z", can_manage: false });
    mount();
    await openPurchase();

    const row = rowOf("공유 안내.md");
    expect(within(row).getByRole("link", { name: "공유 안내.md" }).getAttribute("href")).toBe(`/o/${ORG}/view/ro`);
    expect(within(row).queryByRole("button")).toBeNull();
  });

  it("gives a MEMBER rows that open the read-only document screen: a link, no menu, no fill button", async () => {
    mount("MEMBER");
    await openFolder();
    await screen.findByText("구매 승인 절차.pdf");
    const row = rowOf("구매 승인 절차.pdf");
    expect(within(row).getByRole("link", { name: "구매 승인 절차.pdf" }).getAttribute("href")).toBe(`/o/${ORG}/view/d1`);
    expect(within(row).queryByRole("button")).toBeNull();
    expect(screen.queryByRole("button", { name: /파일 채우기/ })).toBeNull();
  });
});

describe("[파일 채우기] on a waiting document (세부 확정 17)", () => {
  it("is a secondary button in the new-version cell for a file-waiting document only", async () => {
    mount();
    await openPurchase();
    expect(within(rowOf("발주 체크리스트.txt")).getByRole("button", { name: "발주 체크리스트.txt 파일 채우기" })).toBeTruthy();
    expect(within(rowOf("구매 승인 절차.pdf")).queryByRole("button", { name: /파일 채우기/ })).toBeNull();
    expect(within(rowOf("발주 체크리스트.txt")).getByText("파일 대기")).toBeTruthy();
  });

  it("refuses a file of another format with FORMAT_MISMATCH wording and sends nothing", async () => {
    mount();
    await openPurchase();
    const input = within(rowOf("발주 체크리스트.txt")).getByTestId("fill-input-d4");

    await userEvent.upload(input, new File(["x"], "목록.pdf"));

    expect(await screen.findByText("문서와 같은 형식의 파일이 아닙니다. 같은 형식의 파일을 선택하거나 새 문서로 올려 주세요.")).toBeTruthy();
    expect(server.requests.some((request) => request.path.includes("/file/"))).toBe(false);
  });

  it("lets the server decide when the format table could not be loaded, instead of calling every file a mismatch", async () => {
    server.fail("GET", "/formats/", () => new Response("{}", { status: 500 }));
    mount();
    await openPurchase();

    await userEvent.upload(within(rowOf("발주 체크리스트.txt")).getByTestId("fill-input-d4"), new File(["x"], "목록.txt"));

    await waitFor(() => expect(server.requests.some((request) => request.method === "POST" && request.path.endsWith("/documents/d4/file/"))).toBe(true));
    expect(screen.queryByText(/같은 형식의 파일이 아닙니다/)).toBeNull();
  });

  it("sends a same-format file, adds a line to the upload tray and shows the new version waiting in the list", async () => {
    mount();
    await openPurchase();

    await userEvent.upload(within(rowOf("발주 체크리스트.txt")).getByTestId("fill-input-d4"), new File(["x"], "목록.txt"));

    await waitFor(() => expect(server.requests.some((request) => request.method === "POST" && request.path.endsWith("/documents/d4/file/"))).toBe(true));
    const tray = await screen.findByRole("region", { name: "올리기 현황" });
    expect(within(tray).getByText("올리는 중")).toBeTruthy();
    await waitFor(() => expect(within(rowOf("발주 체크리스트.txt")).getByText("새 버전: v1 · 대기")).toBeTruthy());
    expect(within(rowOf("발주 체크리스트.txt")).queryByRole("button", { name: /파일 채우기/ })).toBeNull();
  });

  it("offers no [남은 전송 취소] on the one-file tray of a filled document: there is no server batch to cancel", async () => {
    mount();
    await openPurchase();
    const release = server.hold("POST", "/file/");

    await userEvent.upload(within(rowOf("발주 체크리스트.txt")).getByTestId("fill-input-d4"), new File(["x"], "목록.txt"));

    const tray = await screen.findByRole("region", { name: "올리기 현황" });
    await waitFor(() => expect(within(tray).getByText("올리는 중")).toBeTruthy());
    expect(within(tray).queryByRole("button", { name: "남은 전송 취소" })).toBeNull();
    release();
    await waitFor(() => expect(server.requests.some((request) => request.path.includes("/cancel/"))).toBe(false));
  });

  it("shows 업로드 안 됨 for a waiting document whose server deadline has passed", async () => {
    server.documents.find((doc) => doc.id === "d4")!.pending_expires_at = "2026-12-01T00:00:00Z";
    mount();
    await openPurchase();
    expect(within(rowOf("발주 체크리스트.txt")).getByText("업로드 안 됨")).toBeTruthy();
  });
});

describe("5 second refresh of the list (DR12, DR43)", () => {
  it("re-reads the list while a job is queued or running and shows the new status, and stops when nothing is pending", async () => {
    server.documents.find((doc) => doc.id === "d1")!.target_job = { id: "j1", status: "QUEUED", version_no: 2 };
    mount();
    await openPurchase();
    const reads = () => server.requests.filter((request) => request.method === "GET" && request.path.startsWith("/organizations") && request.path.includes("/documents/?")).length;
    const before = reads();
    expect(within(rowOf("구매 승인 절차.pdf")).getByText("새 버전: v2 · 대기")).toBeTruthy();

    advanceJobs(server);
    await tick();
    await waitFor(() => expect(within(rowOf("구매 승인 절차.pdf")).getByText("새 버전: v2 · 처리 중")).toBeTruthy());
    advanceJobs(server);
    await tick();
    await waitFor(() => expect(within(rowOf("구매 승인 절차.pdf")).getByText("새 버전: v2 · 완료")).toBeTruthy());
    expect(reads()).toBe(before + 2);

    await tick();
    await tick();
    expect(reads()).toBe(before + 2);
  });

  it("announces a finished index at batch level and pauses while the tab is hidden", async () => {
    server.documents.find((doc) => doc.id === "d1")!.target_job = { id: "j1", status: "RUNNING", version_no: 2 };
    mount();
    await openPurchase();
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    document.dispatchEvent(new Event("visibilitychange"));
    advanceJobs(server);
    await tick();
    expect(within(rowOf("구매 승인 절차.pdf")).getByText("새 버전: v2 · 처리 중")).toBeTruthy();

    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
    await act(async () => void document.dispatchEvent(new Event("visibilitychange")));

    await waitFor(() => expect(within(rowOf("구매 승인 절차.pdf")).getByText("새 버전: v2 · 완료")).toBeTruthy());
    expect(await screen.findByText("색인 1개 완료")).toBeTruthy();
  });

  it('marks a row whose status could not be re-read with "상태를 불러오지 못했습니다." and a [다시 조회] that reads again', async () => {
    server.documents.find((doc) => doc.id === "d1")!.target_job = { id: "j1", status: "QUEUED", version_no: 2 };
    mount();
    await openPurchase();
    server.fail("GET", "/documents/", () => new Response("{}", { status: 500 }));

    await tick();

    const row = rowOf("구매 승인 절차.pdf");
    expect(await within(row).findByText("상태를 불러오지 못했습니다.")).toBeTruthy();
    expect(within(row).getByText("구매 승인 절차.pdf")).toBeTruthy();
    advanceJobs(server);
    await userEvent.click(within(row).getByRole("button", { name: "구매 승인 절차.pdf 다시 조회" }));
    await waitFor(() => expect(within(rowOf("구매 승인 절차.pdf")).getByText("새 버전: v2 · 처리 중")).toBeTruthy());
    expect(within(rowOf("구매 승인 절차.pdf")).queryByText("상태를 불러오지 못했습니다.")).toBeNull();
  });
});

describe("the one-line list under 768px", () => {
  it("carries the detail link, the actions menu and the fill button on the line", async () => {
    stubWidth(390);
    mount();
    await screen.findByRole("list", { name: /안의 폴더와 문서/ });
    await userEvent.click(await screen.findByRole("button", { name: "구매 규정" }));
    await screen.findByText("구매 승인 절차.pdf");
    const row = screen.getByText("구매 승인 절차.pdf").closest("li") as HTMLElement;
    expect(within(row).getByRole("link", { name: "구매 승인 절차.pdf" })).toBeTruthy();
    expect(within(row).getByRole("button", { name: "구매 승인 절차.pdf 작업" })).toBeTruthy();
    expect(within(screen.getByText("발주 체크리스트.txt").closest("li") as HTMLElement).getByRole("button", { name: "발주 체크리스트.txt 파일 채우기" })).toBeTruthy();
  });
});
