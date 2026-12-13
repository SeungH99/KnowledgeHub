import { act, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BOM, MD_BODY, doc, mount, push, replace, requestsTo, seededServer, settle, text, type, viewport } from "./editor-test-support";
import type { FakeServer } from "@/components/explorer/test-support";
import { runLeaveGuard } from "@/lib/leave-guard";
import { OTHER } from "./test-support-editing";

// 완료 조건의 세 경로(임시 저장 실패, 잠금 풀림, 충돌)와 그 밖의 거절. 모두 "내 내용이 남는다"를 같이 본다(가짜 API 위의 화면 통합 시험).
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace }), usePathname: () => "/x", useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;
const saveButton = () => screen.queryByRole("button", { name: "저장해 새 버전 만들기" });
const status = () => screen.getByRole("status", { name: "임시 저장 상태" });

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

describe("path 1: the autosave fails", () => {
  it("shows the failed status with a retry button, keeps the text, and the retry saves it", async () => {
    await open();
    server.fail("PUT", "/draft/", () => "network");
    type(" 내가 쓴 글");
    await settle(2000);
    expect(status().textContent).toContain("임시 저장 실패");
    expect(status().textContent).toContain("입력한 내용은 이 화면에 남아 있습니다.");
    expect(text()).toBe(MD_BODY + " 내가 쓴 글");
    fireEvent.click(within(status()).getByRole("button", { name: "다시 시도" }));
    await settle();
    expect(status().textContent).toMatch(/임시 저장됨 · \d\d:\d\d/);
    expect(server.editing.draft("m1")!.content).toBe(BOM + MD_BODY + " 내가 쓴 글");
  });

  it("does not make a new version when the autosave before it fails, and says so above the button", async () => {
    await open();
    server.fail("PUT", "/draft/", () => "network");
    type("x");
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    expect(requestsTo(server, "POST", "/save/")).toHaveLength(0);
    expect(screen.getByText("새 버전을 저장하지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("인터넷 연결을 확인한 뒤 다시 시도해 주세요.")).toBeTruthy();
    expect(text()).toBe(MD_BODY + "x");
  });

  it("tries again on its own with the next edit", async () => {
    await open();
    server.fail("PUT", "/draft/", () => "network");
    type("a");
    await settle(2000);
    expect(status().textContent).toContain("임시 저장 실패");
    type("b");
    await settle(2000);
    expect(status().textContent).toMatch(/임시 저장됨/);
    expect(server.editing.draft("m1")!.content).toBe(BOM + MD_BODY + "ab");
  });

  it("shows a size-limit alert above the save button and keeps the input when the server refuses the size", async () => {
    await open();
    type("x".repeat(2 * 1024 * 1024 + 1));
    await settle(2000);
    const alert = screen.getByText("문서가 너무 커서 저장하지 못했습니다. 내용을 나누어 저장해 주세요.").closest("[role=alert]") as HTMLElement;
    // 알림은 저장 단추 바로 위, 같은 오른쪽 칸에 있다(SB-KH-S09-1440-states ③).
    expect(alert.compareDocumentPosition(saveButton()!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(alert.parentElement).toBe(saveButton()!.parentElement!.parentElement);
    expect(status().textContent).toContain("임시 저장 실패");
    expect(text().length).toBeGreaterThan(2 * 1024 * 1024);
  });

  it("shows the schema alert for content the server cannot store (NUL)", async () => {
    await open();
    type("a\u0000b");
    await settle(2000);
    expect(screen.getByText("저장할 수 없는 내용이 들어 있어 저장하지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("운영자에게 문의해 주세요.")).toBeTruthy();
    expect(text()).toContain("a\u0000b");
  });
});

describe("path 2: the edit lease is lost", () => {
  async function lose() {
    await open();
    server.editing.otherTakesLease(server, "m1");
    type(" 쓰던 글");
    await settle(2000);
  }

  it("says so as an alert, turns the editor read-only, hides save, and keeps my text and the saved draft", async () => {
    await lose();
    const lost = screen.getByRole("alert", { name: "임시 저장 상태" });
    expect(lost.textContent).toContain("편집 잠금이 풀렸습니다");
    expect(saveButton()).toBeNull();
    expect(screen.getByRole("textbox", { name: "구매 용어집.md 원문" }).getAttribute("aria-readonly")).toBe("true");
    expect(text()).toBe(MD_BODY + " 쓰던 글");
    expect(server.editing.draft("m1")!.content).toBe(BOM + MD_BODY + " 쓰던 글");
  });

  it("shows the holder's band instead of the button while somebody else holds the lock, and the button once it is free", async () => {
    await lose();
    await settle(5000);
    expect(screen.getByText("김하늘 님이 편집 중입니다. 끝나면 편집할 수 있습니다.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "편집 시작" })).toBeNull();
    server.editing.releaseLease(server, "m1");
    await settle(5000);
    expect(screen.getByRole("button", { name: "편집 시작" })).toBeTruthy();
  });

  it("takes the lease again with the button and pushes my text, then saving works", async () => {
    await lose();
    server.editing.releaseLease(server, "m1");
    await settle(5000);
    fireEvent.click(screen.getByRole("button", { name: "편집 시작" }));
    await settle(2100);
    expect(screen.queryByRole("alert", { name: "임시 저장 상태" })).toBeNull();
    expect(saveButton()).toBeTruthy();
    expect(screen.getByRole("textbox", { name: "구매 용어집.md 원문" }).getAttribute("aria-readonly")).toBeNull();
    expect(text()).toBe(MD_BODY + " 쓰던 글");
    fireEvent.click(saveButton()!);
    await settle();
    expect(server.editing.doc("m1").versions.at(-1)!.content).toBe(BOM + MD_BODY + " 쓰던 글");
  });

  it("also detects the loss when the save itself is refused", async () => {
    await open();
    server.editing.otherTakesLease(server, "m1");
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    expect(screen.getByRole("alert", { name: "임시 저장 상태" }).textContent).toContain("편집 잠금이 풀렸습니다");
    expect(text()).toBe(MD_BODY);
  });
});

describe("somebody else is editing when I open it", () => {
  beforeEach(() => {
    server.editing.otherTakesLease(server, "m1");
    server.documents.find((item) => item.id === "m1")!.editing_by = { display_name: "김하늘" };
  });

  it("opens read-only with the neutral band and no save button", async () => {
    await open();
    expect(screen.getByText("김하늘 님이 편집 중입니다. 끝나면 편집할 수 있습니다.")).toBeTruthy();
    expect(saveButton()).toBeNull();
    expect(screen.getByRole("textbox", { name: "구매 용어집.md 원문" }).getAttribute("aria-readonly")).toBe("true");
    expect(text()).toBe(MD_BODY);
    expect(screen.queryByRole("button", { name: "편집 시작" })).toBeNull();
  });

  it("shows the start button when the lock frees, and starts editing from the latest text", async () => {
    await open();
    server.editing.releaseLease(server, "m1");
    await settle(5000);
    fireEvent.click(screen.getByRole("button", { name: "편집 시작" }));
    await settle();
    expect(saveButton()).toBeTruthy();
    expect(screen.queryByText(/님이 편집 중입니다/)).toBeNull();
    expect(text()).toBe(MD_BODY);
  });
});

describe("path 3: another version was saved first (conflict)", () => {
  const OTHERS = "다른 사람이 먼저 고친 내용";
  async function conflict() {
    await open();
    type(" 내 내용");
    await settle(2000);
    server.editing.otherSavesVersion(server, "m1", OTHERS);
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
  }

  it("asks with an alertdialog, two buttons stacked, and no danger button", async () => {
    await conflict();
    const dialog = screen.getByRole("alertdialog", { name: "다른 버전이 먼저 저장되었습니다" });
    expect(within(dialog).getByText("내 내용은 임시 저장으로 남아 있습니다.")).toBeTruthy();
    const buttons = within(dialog).getAllByRole("button");
    // 세로로 쌓은 순서는 화면설계서(SB-KH-S09-1440-states ④)대로 [계속 보기] 위, primary 아래다.
    expect(buttons.map((button) => button.textContent)).toEqual(["내 내용 계속 보기", "내 내용 복사하고 최신 버전 열기"]);
    expect(buttons[1].className).toContain("bg-primary");
    expect(buttons[0].parentElement?.className).toContain("flex-col");
    expect(within(dialog).queryByText("이전 충돌 사본을 이번 내용으로 바꿉니다.")).toBeNull();
  });

  it("Esc means keep viewing: the dialog closes and my text stays, with no conversion", async () => {
    await conflict();
    fireEvent.keyDown(document, { key: "Escape" });
    await settle(300);
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(text()).toBe(MD_BODY + " 내 내용");
    expect(requestsTo(server, "POST", "/conflict-copy/")).toHaveLength(0);
  });

  it("copies my text to the conflict copy and opens the latest version in one action", async () => {
    await conflict();
    fireEvent.click(screen.getByRole("button", { name: "내 내용 복사하고 최신 버전 열기" }));
    await settle();
    expect(requestsTo(server, "POST", "/conflict-copy/")).toHaveLength(1);
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(text()).toBe(OTHERS);
    expect(server.editing.doc("m1").copies.get("7")!.content).toBe(BOM + MD_BODY + " 내 내용");
    expect(saveButton()).toBeTruthy();
    // 내 이전 내용은 읽기 전용 패널로 다시 열 수 있다
    fireEvent.click(screen.getByRole("button", { name: "내 이전 내용 보기" }));
    await settle();
    const panel = screen.getByRole("complementary", { name: "내 이전 내용" });
    expect(panel.textContent).toContain(" 내 내용");
    expect(within(panel).getByText(/에 남겨 둔 내용입니다. 30일 동안 보관합니다./)).toBeTruthy();
    fireEvent.click(within(panel).getByRole("button", { name: "닫기" }));
    expect(screen.queryByRole("complementary", { name: "내 이전 내용" })).toBeNull();
  });

  it("shows the earlier copy line and [이전 사본 보기], and overwrites only after the user chose", async () => {
    server.editing.doc("m1").copies.set("7", { id: "old", base_version_id: null, kind: "CONFLICT_COPY", schema_version: 1, content: "예전에 남긴 내용", updated_at: "2026-12-01T05:00:00Z" });
    await conflict();
    const dialog = screen.getByRole("alertdialog");
    expect(within(dialog).getByText("이전 충돌 사본을 이번 내용으로 바꿉니다.")).toBeTruthy();
    expect(within(dialog).getByRole("button", { name: "이전 사본 보기" })).toBeTruthy();
    expect(requestsTo(server, "POST", "/conflict-copy/")).toHaveLength(0);
    // 이전 사본 보기는 패널을 열고 아직 아무것도 덮지 않는다
    fireEvent.click(within(dialog).getByRole("button", { name: "이전 사본 보기" }));
    await settle(300);
    expect(screen.getByRole("complementary", { name: "내 이전 내용" }).textContent).toContain("예전에 남긴 내용");
    expect(server.editing.doc("m1").copies.get("7")!.content).toBe("예전에 남긴 내용");
    // 다시 저장하면 같은 대화상자가 뜨고, 고르면 덮는다
    fireEvent.click(within(screen.getByRole("complementary", { name: "내 이전 내용" })).getByRole("button", { name: "닫기" }));
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "내 내용 복사하고 최신 버전 열기" }));
    await settle();
    const convert = requestsTo(server, "POST", "/conflict-copy/");
    expect(convert).toHaveLength(1);
    expect((convert[0].body as { replace_existing?: boolean }).replace_existing).toBe(true);
    expect(server.editing.doc("m1").copies.get("7")!.content).toBe(BOM + MD_BODY + " 내 내용");
  });

  it("opens the latest version read-only with the band and a polite note when somebody else holds the lock", async () => {
    await conflict();
    server.editing.otherTakesLease(server, "m1", OTHER);
    // 임시 저장은 이미 서버에 있다. 전환 요청이 남의 임대를 보고 읽기 전용으로 연다.
    fireEvent.click(screen.getByRole("button", { name: "내 내용 복사하고 최신 버전 열기" }));
    await settle();
    expect(screen.getByText("김하늘 님이 편집 중입니다. 끝나면 편집할 수 있습니다.")).toBeTruthy();
    expect(screen.getByText("최신 버전을 읽기 전용으로 열었습니다. 내 내용은 '내 이전 내용'에 남아 있습니다.")).toBeTruthy();
    expect(text()).toBe(OTHERS);
    expect(saveButton()).toBeNull();
    expect(server.editing.doc("m1").copies.get("7")!.content).toBe(BOM + MD_BODY + " 내 내용");
  });
});

describe("opening can fail", () => {
  it.each([
    ["TOO_LARGE" as const, "문서가 너무 커서 편집기로 열 수 없습니다.", "파일을 줄여 새 버전으로 올려 주세요."],
    ["NUL" as const, "편집기에서 열 수 없는 글자가 들어 있습니다.", "원본 파일을 고쳐 새 버전으로 올려 주세요."],
  ])("explains a refusal (%s) in two lines and shows no editor", async (refusal, first, second) => {
    server.editing.openRefusal.set("m1", refusal);
    await open();
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText(first)).toBeTruthy();
    expect(within(alert).getByText(second)).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("offers a retry when the connection fails, and opens after it", async () => {
    server.fail("POST", "/edit-lease/", () => "network");
    await open();
    expect(screen.getByText("편집기를 열지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("인터넷 연결을 확인한 뒤 다시 시도해 주세요.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    await settle();
    expect(screen.getByRole("textbox", { name: "구매 용어집.md 원문" })).toBeTruthy();
  });

  it("does not take a lease for a format that has no source editor", async () => {
    server.documents.push(doc({ id: "p1", title: "구매 승인 절차.pdf", format: "pdf" }));
    await open("p1");
    expect(requestsTo(server, "POST", "/edit-lease/")).toHaveLength(0);
    expect(screen.getByText("이 문서는 편집기로 열 수 없습니다.")).toBeTruthy();
  });
});

describe("a document that was never saved (DR38, DR53)", () => {
  beforeEach(() => {
    server.documents.push(doc({ id: "n1", title: "새 문서.md", lifecycle: "DRAFT", active_version: null, target_job: null, visibility: { type: "DEPARTMENTS", departments: [{ id: "dep1", name: "구매팀" }] } }));
    server.editing.seed("n1", []);
  });

  it("opens an empty editor with the folder's scope marked as temporary and a change button, with no search status", async () => {
    await open("n1");
    expect(text()).toBe("");
    expect(screen.getByText("열람 범위: 구매팀")).toBeTruthy();
    expect(screen.getByRole("button", { name: "바꾸기" })).toBeTruthy();
    expect(screen.getByText("저장 전")).toBeTruthy();
  });

  it("asks for the scope once before the first save, sends it, and never asks again", async () => {
    await open("n1");
    type("# 새 글");
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    const dialog = screen.getByRole("dialog", { name: "열람 범위를 확인해 주세요" });
    expect(within(dialog).getByText("저장하면 이 문서가 고른 범위에서 검색됩니다.")).toBeTruthy();
    expect(within(dialog).getByRole("radio", { name: "구매팀 (폴더 기본값)" })).toHaveProperty("checked", true);
    expect(within(dialog).getByRole("radio", { name: "조직 전체" })).toBeTruthy();
    expect(requestsTo(server, "POST", "/save/")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("radio", { name: "조직 전체" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "이 범위로 저장" }));
    await settle(400);
    const saves = requestsTo(server, "POST", "/save/");
    expect(saves).toHaveLength(1);
    expect((saves[0].body as { scope: unknown }).scope).toEqual({ visibility: "ORG", department_ids: [] });
    expect(server.editing.doc("n1").versions[0].content).toBe("# 새 글");
    expect(screen.getByText("새 버전 v1를 저장했습니다.")).toBeTruthy();
    expect(screen.getByText("색인이 끝나면 검색에 쓰입니다.")).toBeTruthy();
    // 두 번째 저장부터는 묻지 않는다
    type(" 더");
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle(400);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(requestsTo(server, "POST", "/save/")).toHaveLength(2);
    expect((requestsTo(server, "POST", "/save/")[1].body as { scope?: unknown }).scope).toBeUndefined();
  });

  it("cancelling the scope question saves nothing", async () => {
    await open("n1");
    type("# 새 글");
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "취소" }));
    await settle(300);
    expect(requestsTo(server, "POST", "/save/")).toHaveLength(0);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
  });

  it("[바꾸기] opens the same question with its own title and the chosen value becomes the first-save default", async () => {
    await open("n1");
    fireEvent.click(screen.getByRole("button", { name: "바꾸기" }));
    await settle();
    const dialog = screen.getByRole("dialog", { name: "열람 범위 바꾸기" });
    expect(within(dialog).getByText("처음 저장할 때 이 범위로 검색에 들어갑니다.")).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("radio", { name: "조직 전체" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "바꾸기" }));
    await settle(300);
    expect(screen.getByText("열람 범위: 조직 전체")).toBeTruthy();
    type("# 새 글");
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    expect(within(screen.getByRole("dialog", { name: "열람 범위를 확인해 주세요" })).getByRole("radio", { name: "조직 전체" })).toHaveProperty("checked", true);
  });
});

describe("widths", () => {
  it("at 900px shows tabs for the source and the preview, one at a time", async () => {
    viewport(900);
    await open();
    const tabs = screen.getByRole("tablist", { name: "원문 또는 미리보기" });
    expect(within(tabs).getByRole("tab", { name: "원문", selected: true })).toBeTruthy();
    expect(screen.getByTitle("미리보기").closest("[hidden]")).not.toBeNull();
    fireEvent.click(within(tabs).getByRole("tab", { name: "미리보기" }));
    expect(screen.getByTitle("미리보기").closest("[hidden]")).toBeNull();
    expect(text()).toBe(MD_BODY);
  });

  it("at 1440px shows both side by side with no tabs", async () => {
    await open();
    expect(screen.queryByRole("tablist")).toBeNull();
    expect(screen.getByTitle("미리보기").closest("[hidden]")).toBeNull();
  });

  it("below 768px is read-only, takes no lease, and says to use a larger screen", async () => {
    viewport(390);
    await open();
    expect(screen.getByText("큰 화면에서 편집할 수 있습니다.")).toBeTruthy();
    expect(requestsTo(server, "POST", "/edit-lease/")).toHaveLength(0);
    expect(saveButton()).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});

describe("closing and leaving", () => {
  it("[닫기] saves the pending text first, asks nothing, and returns to the folder with the row to focus", async () => {
    await open();
    type("!");
    fireEvent.click(screen.getByRole("button", { name: "닫기" }));
    await settle();
    expect(server.editing.draft("m1")!.content).toBe(BOM + MD_BODY + "!");
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(push).toHaveBeenCalledWith("/o/a1000000-0000-4000-8000-000000000001/documents?folder=purchase&row=m1");
  });

  it("[닫기] asks whether to leave only when the text could not be saved", async () => {
    await open();
    server.fail("PUT", "/draft/", () => "network", false);
    type("!");
    fireEvent.click(screen.getByRole("button", { name: "닫기" }));
    await settle();
    expect(push).not.toHaveBeenCalled();
    const dialog = screen.getByRole("alertdialog", { name: "편집을 멈추고 나갈까요?" });
    expect(within(dialog).getByText("임시 저장되지 않은 변경이 사라집니다.")).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "계속 편집" }));
    await settle(300);
    expect(push).not.toHaveBeenCalled();
    expect(text()).toBe(MD_BODY + "!");
  });

  async function clickLink(): Promise<MouseEvent> {
    const link = document.createElement("a");
    link.href = "/o/a1000000-0000-4000-8000-000000000001/ask";
    link.textContent = "질의";
    document.body.append(link);
    const event = new MouseEvent("click", { bubbles: true, cancelable: true });
    link.dispatchEvent(event);
    link.remove();
    return event;
  }

  it("lets a link go at once when everything is saved", async () => {
    await open();
    const event = await clickLink();
    expect(event.defaultPrevented).toBe(false);
    expect(push).not.toHaveBeenCalled();
  });

  it("saves text that is only waiting for the 2 s timer first and then goes, asking nothing", async () => {
    await open();
    type("!");
    const event = await clickLink();
    expect(event.defaultPrevented).toBe(true);
    await settle();
    expect(server.editing.draft("m1")!.content).toBe(BOM + MD_BODY + "!");
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(push).toHaveBeenCalledWith("/o/a1000000-0000-4000-8000-000000000001/ask");
  });

  it("asks the same question as [닫기] only when the text could not be saved", async () => {
    await open();
    server.fail("PUT", "/draft/", () => "network", false);
    type("!");
    await clickLink();
    await settle();
    expect(push).not.toHaveBeenCalled();
    const dialog = screen.getByRole("alertdialog", { name: "편집을 멈추고 나갈까요?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "나가기" }));
    await settle(300);
    expect(push).toHaveBeenCalledWith("/o/a1000000-0000-4000-8000-000000000001/ask");
  });

  it("asks the browser to warn before unloading only while text is unsaved", async () => {
    await open();
    const clean = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(clean);
    expect(clean.defaultPrevented).toBe(false);
    type("!");
    const dirty = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(dirty);
    expect(dirty.defaultPrevented).toBe(true);
  });
});

void act;

describe("leaving while text is on its way (review 1, 3, 4)", () => {
  const HREF = "/o/a1000000-0000-4000-8000-000000000001/documents?folder=sales";

  it("unmounting the editor with text still waiting for the timer sends it once with keepalive instead of dropping it", async () => {
    const view = mount(server, "m1");
    await settle();
    await settle(200);
    const calls: RequestInit[] = [];
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", vi.fn((url: string, init?: RequestInit) => (calls.push(init ?? {}), real(url, init))));
    type("!");
    view.unmount();
    await settle();
    const puts = calls.filter((init) => init.method === "PUT");
    expect(puts).toHaveLength(1);
    expect(puts[0].keepalive).toBe(true);
    expect(server.editing.draft("m1")!.content).toBe(BOM + MD_BODY + "!");
  });

  it("unmounting while a request is on its way sends the newest text right after it", async () => {
    const view = mount(server, "m1");
    await settle();
    await settle(200);
    const release = server.hold("PUT", "/draft/");
    type("a");
    await settle(2000);
    type("b");
    view.unmount();
    release();
    await settle();
    expect(requestsTo(server, "PUT", "/draft/")).toHaveLength(2);
    expect(server.editing.draft("m1")!.content).toBe(BOM + MD_BODY + "ab");
  });

  it("a folder chosen in the editor's tree goes through the same rule: nothing to save means no stop", async () => {
    await open();
    const go = vi.fn();
    expect(runLeaveGuard(HREF, go)).toBe(false);
    expect(go).not.toHaveBeenCalled();
  });

  it("a folder chosen in the tree saves the pending text first and then goes", async () => {
    await open();
    type("!");
    const go = vi.fn();
    expect(runLeaveGuard(HREF, go)).toBe(true);
    await settle();
    expect(server.editing.draft("m1")!.content).toBe(BOM + MD_BODY + "!");
    expect(go).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("a folder chosen in the tree asks when the text could not be saved, and goes only on 나가기", async () => {
    await open();
    server.fail("PUT", "/draft/", () => "network", false);
    type("!");
    const go = vi.fn();
    expect(runLeaveGuard(HREF, go)).toBe(true);
    await settle();
    expect(go).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("alertdialog", { name: "편집을 멈추고 나갈까요?" })).getByRole("button", { name: "나가기" }));
    await settle(300);
    expect(push).toHaveBeenCalledWith(HREF);
  });

  async function loseWithUnsentText() {
    await open();
    const release = server.hold("PUT", "/draft/");
    type("a");
    await settle(2000); // 1번 요청이 날아가 있다
    type("b"); // 아직 못 보낸 글자
    server.editing.otherTakesLease(server, "m1");
    release();
    await settle();
  }

  it("after the lease is lost, text typed since the last successful save still asks before [닫기]", async () => {
    await loseWithUnsentText();
    expect(screen.getByRole("alert", { name: "임시 저장 상태" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "닫기" }));
    await settle();
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByRole("alertdialog", { name: "편집을 멈추고 나갈까요?" })).toBeTruthy();
    expect(text()).toBe(MD_BODY + "ab");
  });

  it("after the lease is lost, links and the tree ask too, and the browser warns before unloading", async () => {
    await loseWithUnsentText();
    const link = document.createElement("a");
    link.href = "/o/a1000000-0000-4000-8000-000000000001/ask";
    document.body.append(link);
    const click = new MouseEvent("click", { bubbles: true, cancelable: true });
    link.dispatchEvent(click);
    link.remove();
    expect(click.defaultPrevented).toBe(true);
    const unload = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(unload);
    expect(unload.defaultPrevented).toBe(true);
    await settle();
    expect(screen.getByRole("alertdialog", { name: "편집을 멈추고 나갈까요?" })).toBeTruthy();
  });

  it("after the lease is lost with everything already on the server, [닫기] goes without asking", async () => {
    await open();
    server.editing.otherTakesLease(server, "m1");
    fireEvent.click(screen.getByRole("button", { name: "저장해 새 버전 만들기" }));
    await settle();
    expect(screen.getByRole("alert", { name: "임시 저장 상태" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "닫기" }));
    await settle();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(push).toHaveBeenCalledTimes(1);
  });

  it("while somebody else holds the lock and I never edited, nothing asks", async () => {
    server.editing.otherTakesLease(server, "m1");
    await open();
    const link = document.createElement("a");
    link.href = "/o/a1000000-0000-4000-8000-000000000001/ask";
    document.body.append(link);
    const click = new MouseEvent("click", { bubbles: true, cancelable: true });
    link.dispatchEvent(click);
    link.remove();
    expect(click.defaultPrevented).toBe(false);
    expect(runLeaveGuard(HREF, vi.fn())).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "닫기" }));
    await settle();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(push).toHaveBeenCalledTimes(1);
  });
});
