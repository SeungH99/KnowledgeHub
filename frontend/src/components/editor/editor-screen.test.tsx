import { act, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BOM, MD_BODY, doc, editorView, mount, previewHtml, push, replace, requestsTo, seededServer, settle, text, type, viewport } from "./editor-test-support";
import type { FakeServer } from "@/components/explorer/test-support";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace }), usePathname: () => "/x", useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"] });
  vi.setSystemTime(new Date("2026-12-13T03:04:30Z"));
  push.mockReset();
  replace.mockReset();
  viewport(1440);
  server = seededServer();
  server.documents.push(doc({ id: "m1" }));
  server.editing.seed("m1", ["v1", "v2", BOM + MD_BODY]);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function open(id = "m1") {
  mount(server, id);
  await settle();
  await settle(200);
}

describe("opening a markdown document (KH-S09)", () => {
  it("takes the edit lease once and shows the document's text with the focus in the editor", async () => {
    await open();
    expect(requestsTo(server, "POST", "/documents/m1/edit-lease/")).toHaveLength(1);
    const box = screen.getByRole("textbox", { name: "구매 용어집.md 원문" });
    expect(document.activeElement).toBe(box);
    expect(text()).toBe(MD_BODY); // BOM은 편집 글자에 없다
  });

  it("shows the header: name with format icon, scope, two status cells, close and one primary save button", async () => {
    await open();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("구매 용어집.md");
    expect(screen.getByText("열람 범위: 구매팀")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "바꾸기" })).toBeNull(); // 처음 저장 전의 문서만 범위를 바꾼다
    expect(screen.getByText("검색 중: v3")).toBeTruthy();
    expect(screen.getByText("새 버전: v3 · 완료")).toBeTruthy();
    expect(screen.getByRole("button", { name: "닫기" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "저장해 새 버전 만들기" })).toBeTruthy();
    expect(screen.getByRole("link", { name: /문서 목록/ }).getAttribute("href")).toBe(`/o/${"a1000000-0000-4000-8000-000000000001"}/documents?folder=purchase`);
  });

  it("hides the second status cell when the document has no new-version job", async () => {
    server.documents.find((item) => item.id === "m1")!.target_job = null;
    await open();
    expect(screen.getByText("검색 중: v3")).toBeTruthy();
    expect(screen.queryByText(/새 버전: v/)).toBeNull();
  });

  it("shows the saved status line from the draft's time", async () => {
    await open();
    expect(screen.getByRole("status", { name: "임시 저장 상태" }).textContent).toMatch(/임시 저장됨 · \d\d:\d\d/);
  });

  it("renders the sanitized preview in a script-less sandbox frame", async () => {
    await open();
    const frame = screen.getByTitle("미리보기") as HTMLIFrameElement;
    expect(frame.getAttribute("sandbox")).toBe("allow-same-origin");
    expect(previewHtml()).toContain("<h1>구매 용어집</h1>");
    expect(previewHtml()).toContain("<table>");
    expect(previewHtml()).not.toContain("onclick");
    expect(screen.getByText("보여 줄 때 안전하지 않은 요소는 빠집니다")).toBeTruthy();
  });

  it("refreshes the preview about 150 ms after typing", async () => {
    await open();
    type("\n\n## 새 절");
    await settle(100);
    expect(previewHtml()).not.toContain("새 절");
    await settle(100);
    expect(previewHtml()).toContain("<h2>새 절</h2>");
  });

  it("shows a text document's text escaped in the preview", async () => {
    server.documents.push(doc({ id: "t1", title: "메모.txt", format: "txt" }));
    server.editing.seed("t1", ["<b>굵게?</b>\r\n둘째 줄"]);
    await open("t1");
    expect(previewHtml()).toContain("&lt;b&gt;굵게?&lt;/b&gt;");
  });
});

describe("autosave (DR39)", () => {
  it("sends the exact text 2 seconds after the last edit and shows saving, then saved", async () => {
    await open();
    type("!");
    await settle(1900);
    expect(requestsTo(server, "PUT", "/draft/")).toHaveLength(0);
    await settle(100);
    const puts = requestsTo(server, "PUT", "/draft/");
    expect(puts).toHaveLength(1);
    expect((puts[0].body as { content: string }).content).toBe(BOM + MD_BODY + "!");
    expect(server.editing.draft("m1")!.content).toBe(BOM + MD_BODY + "!");
    await settle();
    expect(screen.getByRole("status", { name: "임시 저장 상태" }).textContent).toMatch(/임시 저장됨 · \d\d:\d\d/);
  });

  it("shows the saving state while the request is on its way", async () => {
    await open();
    const release = server.hold("PUT", "/draft/");
    type("!");
    await settle(2000);
    expect(screen.getByRole("status", { name: "임시 저장 상태" }).textContent).toBe("임시 저장 중");
    release();
    await settle();
    expect(screen.getByRole("status", { name: "임시 저장 상태" }).textContent).toMatch(/임시 저장됨/);
  });

  it("makes one last try with keepalive when the page is hidden with unsent changes", async () => {
    await open();
    const calls: RequestInit[] = [];
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", vi.fn((url: string, init?: RequestInit) => (calls.push(init ?? {}), real(url, init))));
    type("!");
    act(() => void window.dispatchEvent(new Event("pagehide")));
    await settle();
    expect(calls.find((init) => init.method === "PUT")?.keepalive).toBe(true);
  });
});

describe("saving a new version", () => {
  it("opens and saves with no edits and the stored bytes stay exactly the same (CRLF, BOM, table, footnote, HTML fragment)", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    const saves = requestsTo(server, "POST", "/documents/m1/save/");
    expect(saves).toHaveLength(1);
    expect(requestsTo(server, "PUT", "/draft/")).toHaveLength(0);
    expect((saves[0].body as Record<string, unknown>).scope).toBeUndefined(); // 처음 저장이 아니다
    const versions = server.editing.doc("m1").versions;
    expect(versions).toHaveLength(4);
    expect(versions[3].content).toBe(versions[2].content);
    expect(versions[3].content).toBe(BOM + MD_BODY);
  });

  it("flushes the pending autosave before saving, then shows the success band and refreshes the status cells", async () => {
    await open();
    type("끝");
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    const order = server.requests.filter((item) => item.path.includes("/draft/") || item.path.includes("/save/")).map((item) => item.method);
    expect(order).toEqual(["PUT", "POST"]);
    expect(server.editing.doc("m1").versions[3].content).toBe(BOM + MD_BODY + "끝");
    const band = screen.getByText("새 버전 v4를 저장했습니다.").closest("[role=status]") as HTMLElement;
    expect(band).toBeTruthy();
    expect(within(band).getByText("색인이 끝나면 검색에 쓰입니다.")).toBeTruthy();
    await settle(5000);
    expect(screen.getByText("새 버전: v4 · 대기")).toBeTruthy();
  });

  it("keeps working on the same editor after saving: the next autosave uses the new draft id", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    type("다시");
    await settle(2000);
    const put = requestsTo(server, "PUT", "/draft/").at(-1)!;
    expect((put.body as { draft_id: string }).draft_id).toBe(server.editing.draft("m1")!.id);
    expect(screen.queryByText(/저장하지 못했습니다|임시 저장 실패/)).toBeNull();
  });

  it("shows the busy label on the button while saving", async () => {
    await open();
    const release = server.hold("POST", "/save/");
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    const busy = screen.getByRole("button", { name: "저장 중" });
    expect(busy.getAttribute("aria-busy")).toBe("true");
    release();
    await settle();
    expect(screen.getByRole("button", { name: "저장해 새 버전 만들기" })).toBeTruthy();
  });

  it("refuses an empty document before asking the server", async () => {
    server.documents.push(doc({ id: "e1", title: "빈 문서.md", lifecycle: "DRAFT", active_version: null, target_job: null }));
    server.editing.seed("e1", []);
    await open("e1");
    // 처음 저장이라 범위 확인이 먼저 뜬다. 내용이 비었으면 그 앞에서 막는다.
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    expect(requestsTo(server, "POST", "/save/")).toHaveLength(0);
    expect(screen.queryByRole("dialog")).toBeNull();
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("내용이 비어 있어 저장할 수 없습니다.")).toBeTruthy();
  });
});

describe("what the user cannot see", () => {
  it("shows a role-restricted screen to MEMBER without calling the editing API", async () => {
    mount(server, "m1", "MEMBER");
    await settle();
    expect(requestsTo(server, "POST", "/edit-lease/")).toHaveLength(0);
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("shows the same inaccessible-document panel for a document that is hidden or missing", async () => {
    await open("nope");
    expect(screen.getByRole("heading", { name: "요청한 문서를 열 수 없습니다." })).toBeTruthy();
    expect(requestsTo(server, "POST", "/edit-lease/")).toHaveLength(0);
  });
});

void editorView;
