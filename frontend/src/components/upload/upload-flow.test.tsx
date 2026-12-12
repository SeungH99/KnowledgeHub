import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { ExplorerScreen } from "@/components/explorer/explorer-screen";
import { FakeServer, ORG, seededServer } from "@/components/explorer/test-support";
import { advanceJobs } from "@/components/explorer/test-support-upload";
import { ExplorerProvider } from "@/components/explorer/use-explorer";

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

function mount(role: Organization["role"] = "ADMIN", adminScope: Organization["admin_scope"] = "ORG_ALL") {
  server.role = role;
  server.adminScope = adminScope;
  server.install();
  const org: Organization = { id: ORG, name: "새봄유통", role, admin_scope: role === "ADMIN" ? adminScope : null };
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

async function ready() {
  await screen.findByRole("treeitem", { name: "새봄유통" });
  await screen.findByRole("table", { name: /새봄유통/ });
}

// ---- 가짜 파일과 끌어다 놓기 ----
function file(name: string, size = 10) {
  const made = new File(["x"], name);
  Object.defineProperty(made, "size", { value: size });
  return made;
}
type Entry = Record<string, unknown>;
const fileEntry = (path: string, size = 10): Entry => ({ isFile: true, isDirectory: false, name: path.split("/").at(-1), fullPath: `/${path}`, file: (done: (file: File) => void) => done(file(path.split("/").at(-1)!, size)) });
const dirEntry = (path: string, children: Entry[]): Entry => ({
  isFile: false,
  isDirectory: true,
  name: path.split("/").at(-1),
  fullPath: `/${path}`,
  createReader: () => {
    let sent = false;
    return {
      readEntries: (done: (entries: Entry[]) => void) => {
        done(sent ? [] : children);
        sent = true;
      },
    };
  },
});
const dataTransfer = (entries: Entry[]) => ({ types: ["Files"], items: entries.map((entry) => ({ kind: "file", webkitGetAsEntry: () => entry })), files: [] });

/** 3단계 깊이의 가상 폴더: 자료(a.pdf, 메모.hwp) > 승인(b.md, c.txt), 양식(d.pdf). */
const sampleFolder = () =>
  dirEntry("자료", [fileEntry("자료/a.pdf"), fileEntry("자료/메모.hwp"), dirEntry("자료/승인", [fileEntry("자료/승인/b.md"), fileEntry("자료/승인/c.txt")]), dirEntry("자료/양식", [fileEntry("자료/양식/d.pdf")])]);

const list = () => screen.getByRole("table", { name: /안의 폴더와 문서/ });
const tray = () => screen.getByRole("region", { name: "올리기 현황" });
const dialog = () => screen.getByRole("dialog");
async function dropOnList(entries: Entry[]) {
  fireEvent.drop(list().closest("[data-drop-zone]") as HTMLElement, { dataTransfer: dataTransfer(entries) });
  await screen.findByRole("dialog");
}
const posts = (suffix: string) => server.requests.filter((request) => request.method === "POST" && request.path.endsWith(suffix));
const pollTick = () => act(async () => void vi.advanceTimersByTime(5000));

describe("dropping a folder (DR41, DR49)", () => {
  it("asks first: counts, the skipped file with its reason and the scope with the folder default", async () => {
    mount();
    await ready();

    await dropOnList([sampleFolder()]);

    expect(within(dialog()).getByRole("heading", { name: "새봄유통에 올리기" })).toBeTruthy();
    expect(within(dialog()).getByText("폴더 3개와 파일 4개를 올립니다.")).toBeTruthy();
    const toggle = within(dialog()).getByRole("button", { name: "건너뛸 파일 1개" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    await userEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(within(dialog()).getByText(/\.hwp: \.pdf, \.md, \.txt만 올릴 수 있습니다\./)).toBeTruthy();
    expect(within(dialog()).getByRole("radio", { name: "조직 전체 (폴더 기본값)" })).toHaveProperty("checked", true);
    expect(server.requests.some((request) => request.path.includes("upload-batches"))).toBe(false);
  });

  it("uploads with the folder default when Enter is pressed once in the dialog", async () => {
    mount();
    await ready();
    await dropOnList([sampleFolder()]);

    await userEvent.keyboard("{Enter}");

    await waitFor(() => expect(posts("/file/")).toHaveLength(4));
    expect(screen.queryByRole("dialog")).toBeNull();
    const batch = posts("/upload-batches/")[0];
    expect((batch.body as { items: unknown[] }).items).toHaveLength(5);
    expect((batch.body as { scope: unknown }).scope).toEqual({ visibility: "ORG", department_ids: [] });
    expect(new Set(posts("/file/").map((request) => request.key)).size).toBe(4);
  });

  it("focuses the dialog title when it opens and closes on Cancel without sending anything", async () => {
    mount();
    await ready();
    await dropOnList([sampleFolder()]);
    expect(document.activeElement).toBe(within(dialog()).getByRole("heading", { name: "새봄유통에 올리기" }));

    await userEvent.click(within(dialog()).getByRole("button", { name: "취소" }));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(server.requests.some((request) => request.path.includes("upload-batches"))).toBe(false);
  });

  it("builds the same folder tree on the server and walks the tray from sending to the result", async () => {
    mount();
    await ready();
    await dropOnList([sampleFolder()]);
    await userEvent.click(within(dialog()).getByRole("button", { name: "올리기" }));

    await waitFor(() => expect(posts("/file/")).toHaveLength(4));
    await waitFor(() => expect(within(tray()).getByText("전송 4개 완료 · 색인 0개 완료 · 처리 중 4개")).toBeTruthy());
    expect(within(tray()).getByText("올리는 중")).toBeTruthy();
    const child = (parent: string, name: string) => server.folders.find((folder) => folder.parent === parent && folder.name === name);
    const top = child("root", "자료");
    expect(top).toBeTruthy();
    expect(child(top!.id, "승인")).toBeTruthy();
    expect(child(top!.id, "양식")).toBeTruthy();
    expect(await screen.findByRole("treeitem", { name: "자료" })).toBeTruthy();

    advanceJobs(server);
    advanceJobs(server);
    await pollTick();

    await waitFor(() => expect(within(tray()).getByText("올리기 결과")).toBeTruthy());
    expect(within(tray()).getByText("완료 4개")).toBeTruthy();
    expect(within(tray()).getByText("건너뜀 1개")).toBeTruthy();
    expect(within(tray()).queryByRole("button", { name: "남은 전송 취소" })).toBeNull();
    expect(within(tray()).getByRole("button", { name: "닫기" })).toBeTruthy();
  });

  it("refuses a batch over the server limit inside the dialog, with the reason, and keeps the dialog open", async () => {
    mount();
    await ready();
    const many = Array.from({ length: 51 }, (_, index) => fileEntry(`자료/f${index}.md`));
    await dropOnList([dirEntry("자료", many)]);

    await userEvent.click(within(dialog()).getByRole("button", { name: "올리기" }));

    expect(await within(dialog()).findByText("한 번에 올릴 수 있는 파일 수나 전체 크기를 넘습니다. 나누어 올려 주세요.")).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(posts("/file/")).toHaveLength(0);
  });
});
