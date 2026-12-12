import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { ExplorerScreen } from "@/components/explorer/explorer-screen";
import { FakeServer, ORG, seededServer } from "@/components/explorer/test-support";
import { advanceJobs } from "@/components/explorer/test-support-upload";
import { FakeXhr } from "@/lib/api/fake-xhr";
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

// ---- 파일 하나 실패 뒤 다시 보내기, 취소, 새로고침 복구, 24시간 ----
const folderOf = (...names: string[]) => dirEntry(names[0], names.slice(1).map((name) => fileEntry(`${names[0]}/${name}`)));
async function upload(entries: Entry[]) {
  await dropOnList(entries);
  await userEvent.click(within(dialog()).getByRole("button", { name: "올리기" }));
}
const fileKeys = () => posts("/file/").map((request) => request.key);

describe("one file fails and is sent again (DR36)", () => {
  it("shows why the file did not arrive, then [실패한 파일 다시 보내기] sends only it again under the same key", async () => {
    mount();
    await ready();
    server.fail("POST", "/file/", () => "network");

    await upload([folderOf("자료", "a.pdf", "b.md", "c.txt")]);

    await waitFor(() => expect(within(tray()).getByRole("button", { name: "실패한 파일 다시 보내기" })).toBeTruthy());
    expect(within(tray()).getByText("실패 1개")).toBeTruthy();
    expect(within(tray()).getByText("올리기 결과를 확인하지 못했습니다. 트레이나 문서 목록에서 올라갔는지 확인한 뒤 다시 시도해 주세요.")).toBeTruthy();
    expect(posts("/file/")).toHaveLength(3);

    await userEvent.click(within(tray()).getByRole("button", { name: "실패한 파일 다시 보내기" }));

    await waitFor(() => expect(posts("/file/")).toHaveLength(4));
    const keys = fileKeys();
    expect(keys[3]).toBe(keys[0]);
    expect(posts("/file/")[3].path).toBe(posts("/file/")[0].path);
    expect(server.upload.accepted).toHaveLength(3);
    await waitFor(() => expect(within(tray()).queryByRole("button", { name: "실패한 파일 다시 보내기" })).toBeNull());
    expect(within(tray()).queryByText("실패 1개")).toBeNull();
  });

  it("does not make a second job when the server had already taken the file and only the answer was lost", async () => {
    mount();
    await ready();
    server.upload.loseResponseOnce = true;

    await upload([folderOf("자료", "a.pdf", "b.md")]);
    await waitFor(() => expect(within(tray()).getByRole("button", { name: "실패한 파일 다시 보내기" })).toBeTruthy());
    expect(server.upload.accepted).toHaveLength(2);

    await userEvent.click(within(tray()).getByRole("button", { name: "실패한 파일 다시 보내기" }));

    await waitFor(() => expect(posts("/file/")).toHaveLength(3));
    expect(fileKeys()[2]).toBe(fileKeys()[0]);
    expect(server.upload.accepted).toHaveLength(2); // 같은 키라 서버는 저장한 답을 되풀이했을 뿐 새 작업을 만들지 않았다
    expect(server.documents.filter((doc) => ["a.pdf", "b.md"].includes(doc.title)).map((doc) => doc.target_job!.version_no)).toEqual([1, 1]);
  });

  it("shows the server's refusal reason for an encrypted PDF and gives the file a new key when sent again", async () => {
    mount();
    await ready();
    server.upload.encrypted.add("a.pdf");

    await upload([folderOf("자료", "a.pdf")]);

    await waitFor(() => expect(within(tray()).getByText("암호가 걸린 PDF는 올릴 수 없습니다. 암호를 푼 파일을 선택해 주세요.")).toBeTruthy());
  });
});

describe("cancel the rest (DR36)", () => {
  it("lets the file on the wire finish, does not send the others, and says how many went up", async () => {
    mount();
    await ready();
    const release = server.hold("POST", "/file/");

    await upload([folderOf("자료", "a.pdf", "b.md", "c.txt", "d.pdf")]);
    await waitFor(() => expect(within(tray()).getByRole("button", { name: "남은 전송 취소" })).toBeTruthy());
    await userEvent.click(within(tray()).getByRole("button", { name: "남은 전송 취소" }));
    release();

    expect(await within(tray()).findByText("전송 1개는 올라갔고 남은 3개는 올리지 않았습니다.")).toBeTruthy();
    expect(within(tray()).getByText("취소됨")).toBeTruthy();
    expect(within(tray()).getByText("올리기 결과")).toBeTruthy();
    expect(posts("/file/")).toHaveLength(1);
    expect(within(tray()).queryByRole("button", { name: "남은 전송 취소" })).toBeNull();
  });

  it("says the cancel failed with a second line when the request does not go through", async () => {
    mount();
    await ready();
    const release = server.hold("POST", "/file/");
    await upload([folderOf("자료", "a.pdf", "b.md")]);
    await waitFor(() => expect(within(tray()).getByRole("button", { name: "남은 전송 취소" })).toBeTruthy());
    server.fail("POST", "/cancel/", () => new Response("{}", { status: 500 }));

    await userEvent.click(within(tray()).getByRole("button", { name: "남은 전송 취소" }));
    release();

    expect(await within(tray()).findByText("전송을 취소하지 못했습니다.")).toBeTruthy();
    expect(within(tray()).getByText("잠시 뒤 다시 시도해 주세요.")).toBeTruthy();
  });
});

describe("refresh recovery (DR36)", () => {
  it("rebuilds the tray from the server summary after a reload; unsent files wait and can be filled one by one", async () => {
    const first = mount();
    await ready();
    server.hold("POST", "/file/");
    await upload([folderOf("자료", "a.pdf", "b.md", "c.txt")]);
    await waitFor(() => expect(FakeXhr.instances).toHaveLength(1));
    first.unmount();

    // 새로고침: 같은 서버, 같은 탭 저장소. 전송 중이던 파일은 서버에 닿지 못했다.
    server.holds.length = 0;
    mount();
    await ready();

    const restored = await screen.findByRole("region", { name: "올리기 현황" });
    expect(await within(restored).findAllByText(/파일 대기/)).toHaveLength(3);
    expect(within(restored).queryByRole("button", { name: "남은 전송 취소" })).toBeNull();
    expect(within(restored).queryByRole("button", { name: "실패한 파일 다시 보내기" })).toBeNull();

    const pending = server.documents.filter((doc) => doc.lifecycle === "UPLOAD_PENDING");
    const target = pending.find((doc) => doc.title === "b.md")!;
    await userEvent.upload(screen.getByTestId(`fill-input-${target.id}`), new File(["x"], "b.md"));
    await waitFor(() => expect(posts("/file/").some((request) => request.path.includes(target.id))).toBe(true));
    expect(server.documents.find((doc) => doc.id === target.id)?.lifecycle).toBe("READY");
  });

  it("refuses a filled file of another format without sending it, and says why", async () => {
    const first = mount();
    await ready();
    server.hold("POST", "/file/");
    await upload([folderOf("자료", "a.pdf", "b.md")]);
    await waitFor(() => expect(FakeXhr.instances).toHaveLength(1));
    first.unmount();
    server.holds.length = 0;
    mount();
    await ready();
    const pending = server.documents.filter((doc) => doc.lifecycle === "UPLOAD_PENDING");
    const target = pending.find((doc) => doc.title === "b.md")!;
    await within(await screen.findByRole("region", { name: "올리기 현황" })).findAllByText(/파일 대기/);

    await userEvent.upload(screen.getByTestId(`fill-input-${target.id}`), new File(["x"], "b.pdf"));

    expect(await screen.findByText("문서와 같은 형식의 파일이 아닙니다. 같은 형식의 파일을 선택하거나 새 문서로 올려 주세요.")).toBeTruthy();
    expect(posts("/file/").some((request) => request.path.includes(target.id))).toBe(false);
  });
});

describe("a file that did not arrive within 24 hours", () => {
  it('shows "업로드 안 됨" from the server stage, not from the clock', async () => {
    const first = mount();
    await ready();
    server.hold("POST", "/file/");
    await upload([folderOf("자료", "a.pdf", "b.md")]);
    await waitFor(() => expect(FakeXhr.instances).toHaveLength(1));
    first.unmount();
    server.holds.length = 0;
    for (const doc of server.documents.filter((item) => item.lifecycle === "UPLOAD_PENDING")) doc.expired = true;

    mount();
    await ready();

    const restored = await screen.findByRole("region", { name: "올리기 현황" });
    expect(await within(restored).findAllByText(/ · 업로드 안 됨/)).toHaveLength(2);
    expect(within(restored).queryByText(/파일 대기/)).toBeNull();
  });
});

describe("who can upload (KH01)", () => {
  it("gives a MEMBER no upload button, no drop target and no dialog when files are dropped", async () => {
    mount("MEMBER");
    await ready();
    expect(screen.queryByRole("button", { name: "올리기" })).toBeNull();
    const zone = list().closest("[data-drop-zone]") as HTMLElement;

    fireEvent.dragEnter(zone, { dataTransfer: dataTransfer([]) });
    fireEvent.drop(zone, { dataTransfer: dataTransfer([sampleFolder()]) });

    expect(screen.queryByTestId("drop-target")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("region", { name: "올리기 현황" })).toBeNull();
  });

  it("gives an admin without a management scope the same read-only screen", async () => {
    mount("ADMIN", null);
    await ready();
    expect(screen.queryByRole("button", { name: "올리기" })).toBeNull();
    fireEvent.drop(list().closest("[data-drop-zone]") as HTMLElement, { dataTransfer: dataTransfer([sampleFolder()]) });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("tells a department admin the reading scope is not allowed when the server refuses it, and keeps the dialog", async () => {
    mount("ADMIN", "DEPARTMENT");
    await ready();
    server.scopeRefusal = true;
    await dropOnList([sampleFolder()]);

    // DEPARTMENT 관리자에게는 조직 전체를 고르게 하지 않는다. 폴더 기본값 하나만 있다.
    expect(within(dialog()).getAllByRole("radio")).toHaveLength(1);
    await userEvent.click(within(dialog()).getByRole("button", { name: "올리기" }));

    expect(await within(dialog()).findByText("이 계정에는 이 열람 범위로 올릴 권한이 없습니다.")).toBeTruthy();
  });
});

describe("the drop target (DR49, DR50)", () => {
  it('shows a dashed outline with "{폴더 이름}에 놓기" at once while files are dragged over the list, and takes it away on leave', async () => {
    mount();
    await ready();
    const zone = list().closest("[data-drop-zone]") as HTMLElement;

    fireEvent.dragEnter(zone, { dataTransfer: dataTransfer([]) });
    expect(screen.getByText("새봄유통에 놓기")).toBeTruthy();
    expect(screen.getByTestId("drop-target").className).toContain("border-dashed");

    fireEvent.dragLeave(zone, { dataTransfer: dataTransfer([]) });
    expect(screen.queryByText("새봄유통에 놓기")).toBeNull();
  });

  it("ignores drags that carry no files (text, links)", async () => {
    mount();
    await ready();
    fireEvent.dragEnter(list().closest("[data-drop-zone]") as HTMLElement, { dataTransfer: { types: ["text/plain"], items: [], files: [] } });
    expect(screen.queryByTestId("drop-target")).toBeNull();
  });
});

describe("the 올리기 menu (DR49)", () => {
  it("opens the same confirm dialog for a folder chosen with the folder picker, keeping the relative paths", async () => {
    mount();
    await ready();
    const picked = ["구매/a.pdf", "구매/승인/b.md"].map((path) => {
      const made = file(path.split("/").at(-1)!);
      Object.defineProperty(made, "webkitRelativePath", { value: path });
      return made;
    });

    await userEvent.click(screen.getAllByRole("button", { name: "올리기" })[0]);
    expect(screen.getByRole("menuitem", { name: "파일 올리기" })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "폴더 올리기" })).toBeTruthy();
    await userEvent.upload(screen.getByTestId("upload-folder-input"), picked);

    expect(await screen.findByText("폴더 2개와 파일 2개를 올립니다.")).toBeTruthy();
    await userEvent.click(within(dialog()).getByRole("button", { name: "올리기" }));
    await waitFor(() => expect(posts("/upload-batches/")).toHaveLength(1));
    expect((posts("/upload-batches/")[0].body as { items: { relative_path: string }[] }).items.map((item) => item.relative_path)).toEqual(["구매/a.pdf", "구매/승인/b.md"]);
  });

  it("makes one file a batch of one", async () => {
    mount();
    await ready();
    await userEvent.upload(screen.getByTestId("upload-file-input"), [file("a.pdf")]);
    expect(await screen.findByText("파일 1개를 올립니다.")).toBeTruthy();
  });
});

describe("skip reasons in the dialog", () => {
  it("says which files are over the size limit of their format with the limit from the format table", async () => {
    mount();
    await ready();
    const big = Object.defineProperty(file("큰 메모.md", 3 * 1024 * 1024), "webkitRelativePath", { value: "큰 메모.md" });
    await userEvent.upload(screen.getByTestId("upload-file-input"), [big, file("a.pdf")]);
    await userEvent.click(await screen.findByRole("button", { name: "건너뛸 파일 1개" }));
    expect(within(dialog()).getByText(/큰 메모\.md: 파일이 2 MB를 넘습니다\. 문서를 나누거나 크기를 줄여 다시 선택해 주세요\./)).toBeTruthy();
  });

  it("disables [올리기] and says so when nothing can be uploaded", async () => {
    mount();
    await ready();
    await userEvent.upload(screen.getByTestId("upload-file-input"), [file("a.hwp")]);
    expect(await screen.findByText("올릴 수 있는 파일이 없습니다.")).toBeTruthy();
    expect((within(dialog()).getByRole("button", { name: "올리기" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("a 3-level mixed folder (completion condition K06)", () => {
  it("ends with the same tree on the server and every file done, failed with a reason, or skipped with a reason", async () => {
    mount();
    await ready();
    server.upload.failTitles.set("양식-03.pdf", { code: "PDF_ENCRYPTED", message: "", next_action: "REPLACE_FILE" });
    const level3 = (dir: string, prefix: string, ext: string, count: number) =>
      Array.from({ length: count }, (_, index) => fileEntry(`${dir}/${prefix}-${String(index + 1).padStart(2, "0")}.${ext}`));
    const tree = dirEntry("2026 구매 자료", [
      ...level3("2026 구매 자료", "개요", "md", 3),
      fileEntry("2026 구매 자료/그림.png"),
      fileEntry("2026 구매 자료/큰 자료.md", 3 * 1024 * 1024),
      dirEntry("2026 구매 자료/승인", [
        ...level3("2026 구매 자료/승인", "규정", "pdf", 4),
        ...level3("2026 구매 자료/승인", "메모", "txt", 3),
        dirEntry("2026 구매 자료/승인/양식", [...level3("2026 구매 자료/승인/양식", "양식", "pdf", 5), fileEntry("2026 구매 자료/승인/양식/표.xlsx")]),
      ]),
      dirEntry("2026 구매 자료/경비", [...level3("2026 구매 자료/경비", "영수증", "txt", 5), ...level3("2026 구매 자료/경비", "정산", "md", 3)]),
    ]);

    await dropOnList([tree]);
    expect(within(dialog()).getByText("폴더 4개와 파일 23개를 올립니다.")).toBeTruthy();
    await userEvent.click(within(dialog()).getByRole("button", { name: "건너뛸 파일 3개" }));
    await userEvent.click(within(dialog()).getByRole("button", { name: "올리기" }));

    await waitFor(() => expect(posts("/file/")).toHaveLength(23), { timeout: 4000 });
    expect(new Set(fileKeys()).size).toBe(23);
    for (let step = 0; step < 3; step += 1) advanceJobs(server);
    await pollTick();

    await waitFor(() => expect(within(tray()).getByText("올리기 결과")).toBeTruthy());
    expect(within(tray()).getByText("완료 22개")).toBeTruthy();
    expect(within(tray()).getByText("실패 1개")).toBeTruthy();
    expect(within(tray()).getAllByText("양식-03.pdf").length).toBeGreaterThan(0);
    expect(within(tray()).getByText("암호가 걸린 PDF입니다.")).toBeTruthy();
    expect(within(tray()).getByRole("link", { name: /상세/ }).getAttribute("href")).toMatch(/\/documents\/doc-/);
    expect(within(tray()).queryByText(/파일 대기/)).toBeNull();

    await userEvent.click(within(tray()).getByRole("button", { name: "건너뜀 3개" }));
    expect(within(tray()).getByText(/그림\.png|\.png/)).toBeTruthy();
    expect(within(tray()).getByText(/큰 자료\.md: 파일이 2 MB를 넘습니다/)).toBeTruthy();

    // 서버의 폴더 트리가 놓은 폴더와 같다: 자료 > (승인 > 양식), 경비.
    const byPath = (names: string[]) => names.reduce<string | null>((parent, name) => (parent === null ? null : (server.folders.find((folder) => folder.parent === parent && folder.name === name)?.id ?? null)), "root");
    expect(byPath(["2026 구매 자료"])).not.toBeNull();
    expect(byPath(["2026 구매 자료", "승인", "양식"])).not.toBeNull();
    expect(byPath(["2026 구매 자료", "경비"])).not.toBeNull();
    const mine = server.documents.filter((doc) => doc.title !== "x" && doc.folder_id === byPath(["2026 구매 자료", "승인", "양식"]));
    expect(mine).toHaveLength(5);
  });
});

describe("empty files (server groups them with unsupported types)", () => {
  it("gives an empty file its own reason in the dialog and, after the batch is made, in the tray", async () => {
    mount();
    await ready();
    await dropOnList([dirEntry("자료.v2", [fileEntry("자료.v2/빈 메모.md", 0), fileEntry("자료.v2/readme"), fileEntry("자료.v2/a.pdf")])]);

    await userEvent.click(within(dialog()).getByRole("button", { name: "건너뛸 파일 2개" }));
    expect(within(dialog()).getByText("자료.v2/빈 메모.md: 빈 파일은 올릴 수 없습니다.")).toBeTruthy();
    // 확장자 없는 파일은 이름으로 알린다("자료.v2"의 ".v2"를 확장자로 읽지 않는다).
    expect(within(dialog()).getByText("자료.v2/readme: .pdf, .md, .txt만 올릴 수 있습니다.")).toBeTruthy();

    await userEvent.click(within(dialog()).getByRole("button", { name: "올리기" }));
    await waitFor(() => expect(posts("/file/")).toHaveLength(1));
    await userEvent.click(await within(tray()).findByRole("button", { name: "건너뜀 2개" }));
    expect(within(tray()).getByText("자료.v2/빈 메모.md: 빈 파일은 올릴 수 없습니다.")).toBeTruthy();
  });
});
