import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { ExplorerScreen } from "@/components/explorer/explorer-screen";
import { FakeServer, ORG, seededServer } from "@/components/explorer/test-support";
import { advanceJobs } from "@/components/explorer/test-support-upload";
import { ExplorerProvider } from "@/components/explorer/use-explorer";
import { UploadSessionProvider } from "./upload-session";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => `/o/${ORG}/documents`, useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;

function Harness({ view }: { view: "explorer" | "detail" }) {
  const org: Organization = { id: ORG, name: "새봄유통", role: "ADMIN", admin_scope: "ORG_ALL" };
  const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
  // OrgShell과 같은 짜임: 올리기 세션은 탐색기 화면과 문서 상세 화면 위에 하나다.
  return (
    <OrgContext.Provider value={{ org, session }}>
      <UploadSessionProvider>
        {view === "explorer" ? (
          <ExplorerProvider>
            <ExplorerScreen />
          </ExplorerProvider>
        ) : (
          <p>문서 상세 화면</p>
        )}
      </UploadSessionProvider>
    </OrgContext.Provider>
  );
}

beforeEach(() => {
  sessionStorage.clear();
  server = seededServer();
  server.install();
  vi.stubGlobal("matchMedia", (query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0);
    return { media: query, matches: 1440 >= min, addEventListener() {}, removeEventListener() {} };
  });
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function file(name: string) {
  const made = new File(["x"], name);
  Object.defineProperty(made, "size", { value: 10 });
  return made;
}
const fileEntry = (path: string) => ({ isFile: true, isDirectory: false, name: path.split("/").at(-1), fullPath: `/${path}`, file: (done: (file: File) => void) => done(file(path.split("/").at(-1)!)) });
const dirEntry = (path: string, children: object[]) => ({
  isFile: false,
  isDirectory: true,
  name: path,
  fullPath: `/${path}`,
  createReader: () => {
    let sent = false;
    return { readEntries: (done: (entries: object[]) => void) => { done(sent ? [] : children); sent = true; } };
  },
});
const posts = (suffix: string) => server.requests.filter((request) => request.method === "POST" && request.path.endsWith(suffix));
/** RTL의 waitFor는 setInterval로 도는데 이 시험은 setInterval을 가짜로 바꿔 두었다(5초 조회 때문). DOM이 안 바뀌는 조건은 진짜 setTimeout으로 기다린다. */
async function eventually(check: () => void, timeout = 3000) {
  const end = Date.now() + timeout;
  for (;;) {
    try {
      return check();
    } catch (error) {
      if (Date.now() > end) throw error;
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
  }
}
const tick = () => act(async () => void vi.advanceTimersByTime(5000));

async function startBatch(view: ReturnType<typeof render>) {
  await screen.findByRole("treeitem", { name: "새봄유통" });
  const zone = (await screen.findByRole("table", { name: /안의 폴더와 문서/ })).closest("[data-drop-zone]") as HTMLElement;
  const entries = [dirEntry("자료", [fileEntry("자료/a.pdf"), fileEntry("자료/b.md"), fileEntry("자료/c.txt")])];
  fireEvent.drop(zone, { dataTransfer: { types: ["Files"], items: entries.map((entry) => ({ kind: "file", webkitGetAsEntry: () => entry })), files: [] } });
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "올리기" }));
  void view;
}

describe("one upload session per organization screen (review 1)", () => {
  it("keeps sending when the explorer goes away (the detail screen) and shows the same single tray when it comes back", async () => {
    const view = render(<Harness view="explorer" />);
    const release = server.hold("POST", "/file/");
    await startBatch(view);
    await waitFor(() => expect(screen.getByRole("region", { name: "올리기 현황" })).toBeTruthy());

    view.rerender(<Harness view="detail" />);
    expect(screen.getByText("문서 상세 화면")).toBeTruthy();
    release();
    await eventually(() => expect(posts("/file/")).toHaveLength(3));
    expect(server.upload.accepted).toHaveLength(3);

    view.rerender(<Harness view="explorer" />);
    const tray = await screen.findByRole("region", { name: "올리기 현황" });
    expect(within(tray).getAllByRole("group")).toHaveLength(1);
    expect(within(tray).queryByText(/파일 대기/)).toBeNull();
    // 두 번째 관리자가 서버 요약을 다시 읽어 묶음을 되살리지 않았다(복구는 세션이 시작할 때 한 번뿐).
    expect(server.requests.filter((request) => request.method === "GET" && /upload-batches\/[^/]+\/$/.test(request.path))).toHaveLength(0);

    advanceJobs(server);
    advanceJobs(server);
    await tick();
    await waitFor(() => expect(within(tray).getByText("올리기 결과")).toBeTruthy());
    expect(within(tray).getByText("완료 3개")).toBeTruthy();
  });

  it("polls the batch while the explorer is away, so the result is already there on return", async () => {
    const view = render(<Harness view="explorer" />);
    await startBatch(view);
    await eventually(() => expect(posts("/file/")).toHaveLength(3));

    view.rerender(<Harness view="detail" />);
    advanceJobs(server);
    advanceJobs(server);
    await tick();
    await eventually(() => expect(server.requests.some((request) => request.method === "GET" && /upload-batches\/[^/]+\/$/.test(request.path))).toBe(true));

    view.rerender(<Harness view="explorer" />);
    const tray = await screen.findByRole("region", { name: "올리기 현황" });
    expect(await within(tray).findByText("올리기 결과")).toBeTruthy();
  });

  it("can still cancel the rest after coming back, and the queue does not keep sending", async () => {
    const view = render(<Harness view="explorer" />);
    const release = server.hold("POST", "/file/");
    await startBatch(view);
    await waitFor(() => expect(screen.getByRole("button", { name: "남은 전송 취소" })).toBeTruthy());

    view.rerender(<Harness view="detail" />);
    view.rerender(<Harness view="explorer" />);
    await userEvent.click(await screen.findByRole("button", { name: "남은 전송 취소" }));
    release();

    expect(await screen.findByText("전송 1개는 올라갔고 남은 2개는 올리지 않았습니다.")).toBeTruthy();
    expect(posts("/file/")).toHaveLength(1);
  });

  it("stops sending when the session goes away (sign-out or another organization)", async () => {
    const view = render(<Harness view="explorer" />);
    const release = server.hold("POST", "/file/");
    await startBatch(view);
    await waitFor(() => expect(screen.getByRole("button", { name: "남은 전송 취소" })).toBeTruthy());

    view.unmount();
    release();
    await new Promise((resolve) => setTimeout(resolve, 30));

    expect(posts("/file/").length).toBeLessThanOrEqual(1);
  });
});
