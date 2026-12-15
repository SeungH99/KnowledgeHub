import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Role, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { FakeServer, ORG, seededServer, type FakeDoc } from "@/components/explorer/test-support";
import { advanceJobs } from "@/components/explorer/test-support-upload";
import { DocumentDetailScreen } from "./document-detail";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;

function mount(documentId: string, role: Role = "ADMIN") {
  server.role = role;
  server.install();
  const org: Organization = { id: ORG, name: "새봄유통", role, admin_scope: role === "ADMIN" ? "ORG_ALL" : null };
  const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
  return render(
    <OrgContext.Provider value={{ org, session }}>
      <DocumentDetailScreen documentId={documentId} />
    </OrgContext.Provider>,
  );
}

const doc = (extra: Partial<FakeDoc> & { id: string }): FakeDoc => ({
  title: "구매 승인 절차.pdf",
  format: "pdf",
  folder_id: "approval",
  updated_at: "2026-12-09T00:00:00Z",
  lifecycle: "READY",
  visibility: { type: "DEPARTMENTS", departments: [{ id: "dep1", name: "구매팀" }] },
  active_version: { version_no: 1 },
  target_job: { id: "job-a", status: "READY", version_no: 1 },
  ...extra,
});
const failure = (code: string, next_action: "REPLACE_FILE" | "RETRY" | "CONTACT_OPERATOR") => ({ code, message: "서버 문구", next_action });
// 5초 갱신은 useEffect가 등록한다. 제목이 DOM에 나온 뒤에도 effect가 아직 안 돌았을 수 있고, 등록 전에 시간을 돌리면 아무 일도 없다.
// 그래서 등록될 때까지 진짜 타이머로 기다린다(이 describe에서는 setInterval만 가짜다). 가짜 시간은 돌리지 않는다.
// vi.waitFor를 쓰지 않는 이유: 가짜 타이머가 켜져 있으면 확인할 때마다 가짜 시간을 50ms 돌려서 tick()이 5000ms보다 많이 돈다.
// Testing Library의 waitFor도 쓸 수 없다. setInterval이 가짜인 동안에는 DOM이 바뀔 때만 다시 확인한다.
async function refreshRegistered() {
  const deadline = performance.now() + 1000;
  while (vi.getTimerCount() === 0) {
    if (performance.now() > deadline) throw new Error("5초 갱신이 등록되지 않았다");
    await new Promise((resolve) => setTimeout(resolve, 5));
  }
}
const tick = async () => {
  await refreshRegistered();
  await act(async () => void vi.advanceTimersByTime(5000));
};
const heading = () => screen.findByRole("heading", { level: 1, name: /\.(pdf|md|txt)$/ });

beforeEach(() => {
  push.mockReset();
  server = seededServer();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a healthy document (KH-S05)", () => {
  it("shows the file name as the focused title, the folder path, the scope, the two status cells and one primary action", async () => {
    server.documents.push(doc({ id: "h1" }));
    mount("h1");

    const title = await heading();
    expect(title.textContent).toBe("구매 승인 절차.pdf");
    await waitFor(() => expect(document.activeElement).toBe(title));
    expect(await screen.findByText("구매 규정 / 승인 절차")).toBeTruthy();
    expect(screen.getByText(/열람 범위 구매팀/)).toBeTruthy();
    const status = screen.getByText("검색 중", { selector: "dt" }).closest("dl") as HTMLElement;
    expect(within(status).getByText("검색 중: v1")).toBeTruthy();
    expect(within(status).getByText("새 버전: v1 · 완료")).toBeTruthy();
    expect(screen.getByRole("button", { name: "원본 교체" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "수동 재색인" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "다시 시도" })).toBeNull();
    expect(screen.getByRole("button", { name: "문서 삭제" })).toBeTruthy();
  });

  it('links "← 문서 목록" back to the explorer at that folder', async () => {
    server.documents.push(doc({ id: "h1" }));
    mount("h1");
    await heading();
    const back = screen.getByRole("link", { name: /문서 목록/ });
    expect(back.getAttribute("href")).toBe(`/o/${ORG}/documents?folder=approval`);
  });

  it("hides the second status cell when there is no new version job", async () => {
    server.documents.push(doc({ id: "h2", target_job: null }));
    mount("h2");
    await heading();
    expect(screen.queryByText(/새 버전:/)).toBeNull();
    expect(screen.queryByText("새 버전", { selector: "dt" })).toBeNull();
  });
});

/** 행 안의 단추와 할 일 문장이 놓인 순서(SB-KH-S05-1440 6, 7, 8): 단추들이 먼저, 문장은 그 뒤 같은 줄. */
function actionOrder() {
  const row = screen.getAllByRole("button", { name: /^(다시 시도|원본 교체|수동 재색인)$/ })[0].parentElement as HTMLElement;
  return Array.from(row.children).map((child) => child.textContent?.trim());
}

describe("the action row order (SB-KH-S05-1440)", () => {
  it("puts [다시 시도] [원본 교체] [수동 재색인] first and the to-do sentence after them for a retry failure", async () => {
    server.documents.push(doc({ id: "o1", target_job: { id: "job-o", status: "FAILED", version_no: 2, failure: failure("EMBEDDING_FAILED", "RETRY") } }));
    mount("o1");
    await heading();
    expect(actionOrder()).toEqual(["다시 시도", "원본 교체", "수동 재색인", "잠시 뒤에 시도해 주세요."]);
  });

  it("puts [원본 교체] [수동 재색인] and then the sentence for a replace-file failure that still has a searchable version", async () => {
    server.documents.push(doc({ id: "o2", target_job: { id: "job-o", status: "FAILED", version_no: 2, failure: failure("PDF_ENCRYPTED", "REPLACE_FILE") } }));
    mount("o2");
    await heading();
    expect(actionOrder()).toEqual(["원본 교체", "수동 재색인", "암호를 푼 파일을 선택해 주세요."]);
  });

  it("is just [원본 교체] [수동 재색인] for a healthy document and while a job runs", async () => {
    server.documents.push(doc({ id: "o3" }), doc({ id: "o4", target_job: { id: "job-p", status: "RUNNING", version_no: 2 } }));
    const first = mount("o3");
    await heading();
    expect(actionOrder()).toEqual(["원본 교체", "수동 재색인"]);
    first.unmount();

    mount("o4");
    await heading();
    expect(actionOrder()).toEqual(["원본 교체", "수동 재색인"]);
  });
});

describe("a failed new version (DR29, DR36)", () => {
  it("shows the alert frame, the fixed cause for the code and, for RETRY, [다시 시도] as the one primary action with its sentence", async () => {
    server.documents.push(doc({ id: "f1", active_version: { version_no: 1 }, target_job: { id: "job-f", status: "FAILED", version_no: 2, failure: failure("EMBEDDING_FAILED", "RETRY") } }));
    mount("f1");
    await heading();

    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("새 버전 v2 처리에 실패했습니다.")).toBeTruthy();
    expect(within(alert).getByText("실패 원인: 검색에 쓸 정보를 만들지 못했습니다.")).toBeTruthy();
    expect(within(alert).getByText("v1 버전은 계속 검색에 쓰입니다.")).toBeTruthy();
    expect(within(alert).queryByText(/EMBEDDING|서버 문구|job-f/)).toBeNull();
    expect(screen.getByRole("button", { name: "다시 시도" }).className).toContain("bg-primary");
    expect(screen.getByText("잠시 뒤에 시도해 주세요.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "원본 교체" }).className).not.toContain("bg-primary");
  });

  it("asks for the retry with an idempotency key and then shows the job waiting with the confirmed reason on the disabled actions", async () => {
    server.documents.push(doc({ id: "f1", target_job: { id: "job-f", status: "FAILED", version_no: 2, failure: failure("EMBEDDING_FAILED", "RETRY") } }));
    mount("f1");
    await heading();

    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));

    await waitFor(() => expect(server.requests.some((request) => request.path.endsWith("/jobs/job-f/retry/") && request.key)).toBe(true));
    expect(await screen.findByText("새 버전: v3 · 대기")).toBeTruthy();
    expect(screen.getAllByText("새 버전 v3 작업이 끝나면 누를 수 있습니다.").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "원본 교체" }).getAttribute("aria-disabled")).toBe("true");
    expect(screen.getByRole("button", { name: "수동 재색인" }).getAttribute("aria-disabled")).toBe("true");
    expect(screen.queryByRole("button", { name: "다시 시도" })).toBeNull();
  });

  it("for a replace-file failure with no active version makes [원본 교체] the primary action, hides [다시 시도] and says nothing is searchable yet", async () => {
    server.documents.push(doc({ id: "f2", active_version: null, target_job: { id: "job-e", status: "FAILED", version_no: 1, failure: failure("PDF_ENCRYPTED", "REPLACE_FILE") } }));
    mount("f2");
    await heading();

    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("새 버전 v1 처리에 실패했습니다.")).toBeTruthy();
    expect(within(alert).getByText("실패 원인: 암호가 걸린 PDF입니다.")).toBeTruthy();
    expect(within(alert).getByText("아직 검색에 쓰이는 버전이 없습니다.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "원본 교체" }).className).toContain("bg-primary");
    expect(screen.getByText("암호를 푼 파일을 선택해 주세요.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "다시 시도" })).toBeNull();
    expect(screen.queryByRole("button", { name: "수동 재색인" })).toBeNull();
    expect(screen.getByText("검색 버전 없음")).toBeTruthy();
  });

  it("for a contact-the-operator failure shows the line and no retry or replace button", async () => {
    server.documents.push(doc({ id: "f3", target_job: { id: "job-w", status: "FAILED", version_no: 2, failure: failure("WORKER_LOST", "CONTACT_OPERATOR") } }));
    mount("f3");
    await heading();
    expect(screen.getByText("실패 원인: 처리가 여러 번 중단되어 끝내지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("운영자에게 문의해 주세요.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "다시 시도" })).toBeNull();
    expect(screen.queryByRole("button", { name: "원본 교체" })).toBeNull();
  });

  it("uses the INTERNAL_ERROR wording for a code that is not in the table, but keeps the server's next action", async () => {
    server.documents.push(doc({ id: "f4", target_job: { id: "job-x", status: "FAILED", version_no: 2, failure: failure("SOMETHING_NEW", "REPLACE_FILE") } }));
    mount("f4");
    await heading();
    expect(screen.getByText("실패 원인: 처리 중 문제가 생겼습니다.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "원본 교체" }).className).toContain("bg-primary");
  });

  it.each([
    ["LIMIT_EXCEEDED", "쪽·장·행 수가 처리할 수 있는 한도를 넘습니다.", "문서를 나누거나 크기를 줄여 다시 선택해 주세요."],
    ["ARCHIVE_TOO_LARGE", "파일 안의 내용이 처리할 수 있는 크기를 넘습니다.", "내용을 줄이거나 문서를 나누어 다시 선택해 주세요."],
    ["PARSE_RESOURCE_LIMIT", "파일이 너무 복잡해 처리를 중단했습니다.", "문서를 나누거나 크기를 줄여 다시 선택해 주세요."],
    ["FORMAT_MISMATCH", "문서와 같은 형식의 파일이 아닙니다.", "같은 형식의 파일을 선택하거나 새 문서로 올려 주세요."],
  ])("shows the confirmed cause and to-do for %s", async (code, cause, todo) => {
    server.documents.push(doc({ id: "f5", target_job: { id: "job-y", status: "FAILED", version_no: 2, failure: failure(code, "REPLACE_FILE") } }));
    mount("f5");
    await heading();
    expect(screen.getByText(`실패 원인: ${cause}`)).toBeTruthy();
    expect(screen.getByText(todo)).toBeTruthy();
  });
});

describe("while a job runs (DR12, DR43)", () => {
  // 시간을 돌리는 시험에만 가짜 setInterval을 건다. 화면을 띄우기 전에 켜 둬야 5초 갱신이 가짜 타이머에 등록된다.
  // 가짜인 동안 Testing Library의 waitFor는 DOM이 바뀔 때만 다시 확인하므로 다른 시험에는 걸지 않는다.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  });

  it("disables the duplicate actions with the reason and re-reads every 5 seconds until the job is done", async () => {
    server.documents.push(doc({ id: "p1", target_job: { id: "job-p", status: "QUEUED", version_no: 2 } }));
    mount("p1");
    await heading();
    expect(screen.getByRole("button", { name: "원본 교체" }).getAttribute("aria-disabled")).toBe("true");
    const reasonId = screen.getByRole("button", { name: "원본 교체" }).getAttribute("aria-describedby");
    expect(document.getElementById(reasonId!)?.textContent).toBe("새 버전 v2 작업이 끝나면 누를 수 있습니다.");

    advanceJobs(server);
    await tick();
    expect(await screen.findByText("새 버전: v2 · 처리 중")).toBeTruthy();
    advanceJobs(server);
    await tick();
    expect(await screen.findByText("새 버전: v2 · 완료")).toBeTruthy();
    expect(screen.getByText("검색 중: v2")).toBeTruthy();
    expect(screen.getByRole("button", { name: "원본 교체" }).getAttribute("aria-disabled")).toBeNull();
    expect(screen.getByText("새 버전 v2 처리가 끝나 검색에 쓰입니다.")).toBeTruthy();
  });

  it("keeps the header and puts a way to read the status again in the status area when only the re-read fails", async () => {
    server.documents.push(doc({ id: "p2", target_job: { id: "job-p", status: "QUEUED", version_no: 2 } }));
    mount("p2");
    await heading();
    server.fail("GET", "/documents/p2/", () => new Response("{}", { status: 500 }));

    await tick();

    expect(await screen.findByText("상태를 불러오지 못했습니다.")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("구매 승인 절차.pdf");
    await userEvent.click(screen.getByRole("button", { name: "다시 조회" }));
    await waitFor(() => expect(screen.queryByText("상태를 불러오지 못했습니다.")).toBeNull());
  });

  it("clears the title and content and shows the neutral line when access is lost during a refresh", async () => {
    server.documents.push(doc({ id: "p3", target_job: { id: "job-p", status: "QUEUED", version_no: 2 } }));
    mount("p3");
    await heading();
    server.documents = server.documents.filter((item) => item.id !== "p3");

    await tick();

    expect(await screen.findByRole("heading", { level: 1, name: "요청한 문서를 열 수 없습니다." })).toBeTruthy();
    expect(screen.queryByText("구매 승인 절차.pdf")).toBeNull();
    expect(screen.queryByRole("button", { name: "문서 삭제" })).toBeNull();
    expect(screen.getByText("문서 목록에서 다시 선택해 주세요.")).toBeTruthy();
  });
});

describe("replacing the original ([원본 교체])", () => {
  it("opens the file picker, then shows the file with [교체 요청]; sending posts a new version and the job shows as waiting", async () => {
    server.documents.push(doc({ id: "r1" }));
    mount("r1");
    await heading();

    await userEvent.upload(screen.getByTestId("replace-input"), new File(["x".repeat(10)], "구매 승인 절차_개정.pdf"));

    expect(screen.getByText("구매 승인 절차_개정.pdf")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "교체 요청" }));

    await waitFor(() => expect(server.requests.some((request) => request.method === "POST" && request.path.endsWith("/documents/r1/versions/") && request.key)).toBe(true));
    expect(await screen.findByText("새 버전: v2 · 대기")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "교체 요청" })).toBeNull();
  });

  it("refuses a file of another format with the confirmed line and does not send it", async () => {
    server.documents.push(doc({ id: "r2" }));
    mount("r2");
    await heading();

    await userEvent.upload(screen.getByTestId("replace-input"), new File(["x"], "개정.md"));

    const error = await screen.findByText("문서와 같은 형식의 파일이 아닙니다. 같은 형식의 파일을 선택하거나 새 문서로 올려 주세요.");
    expect(error.closest("[role=alert]")).toBeTruthy();
    expect((screen.getByRole("button", { name: "교체 요청" }) as HTMLButtonElement).disabled).toBe(true);
    expect(server.requests.some((request) => request.path.endsWith("/versions/"))).toBe(false);
  });

  it("says the extension is not a supported one, not that the format differs, when no format matches", async () => {
    server.documents.push(doc({ id: "r4" }));
    mount("r4");
    await heading();

    await userEvent.upload(screen.getByTestId("replace-input"), new File(["x"], "개정.hwp"));

    const error = await screen.findByText(".pdf, .md, .txt만 올릴 수 있습니다.");
    expect(error.closest("[role=alert]")).toBeTruthy();
    expect(screen.queryByText(/같은 형식의 파일이 아닙니다/)).toBeNull();
    expect((screen.getByRole("button", { name: "교체 요청" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("uses the confirmed job wording when the server refuses the replacement for its page, chapter or row count", async () => {
    server.documents.push(doc({ id: "r5" }));
    mount("r5");
    await heading();
    server.fail("POST", "/versions/", () => new Response(JSON.stringify({ status: 413, code: "LIMIT_EXCEEDED", next_action: "REPLACE_FILE" }), { status: 413, headers: { "Content-Type": "application/problem+json" } }));
    await userEvent.upload(screen.getByTestId("replace-input"), new File(["x"], "개정.pdf"));

    await userEvent.click(screen.getByRole("button", { name: "교체 요청" }));

    expect(await screen.findByText("쪽·장·행 수가 처리할 수 있는 한도를 넘습니다. 문서를 나누거나 크기를 줄여 다시 선택해 주세요.")).toBeTruthy();
    expect(screen.queryByText(/한 번에 올릴 수 있는 파일 수/)).toBeNull();
  });

  it("shows the server's refusal under the file and the failure line when the request itself fails", async () => {
    server.documents.push(doc({ id: "r3" }));
    mount("r3");
    await heading();
    server.fail("POST", "/versions/", () => new Response("{}", { status: 500 }));
    await userEvent.upload(screen.getByTestId("replace-input"), new File(["x"], "개정.pdf"));

    await userEvent.click(screen.getByRole("button", { name: "교체 요청" }));

    expect(await screen.findByText("원본을 교체하지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("잠시 뒤 다시 시도해 주세요.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "교체 요청" })).toBeTruthy();
  });
});

describe("reindex and delete", () => {
  it("requests a manual reindex with a key", async () => {
    server.documents.push(doc({ id: "x1" }));
    mount("x1");
    await heading();
    await userEvent.click(screen.getByRole("button", { name: "수동 재색인" }));
    await waitFor(() => expect(server.requests.some((request) => request.path.endsWith("/documents/x1/reindex/") && request.key)).toBe(true));
    expect(await screen.findByText("새 버전: v2 · 대기")).toBeTruthy();
  });

  it("says the reindex could not be requested, with the second line", async () => {
    server.documents.push(doc({ id: "x2" }));
    mount("x2");
    await heading();
    server.fail("POST", "/reindex/", () => "network");
    await userEvent.click(screen.getByRole("button", { name: "수동 재색인" }));
    expect(await screen.findByText("재색인을 요청하지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("인터넷 연결을 확인한 뒤 다시 시도해 주세요.")).toBeTruthy();
  });

  it("confirms the delete with the document's name, returns focus to the opener on cancel, and on confirm goes back to the folder", async () => {
    server.documents.push(doc({ id: "d9" }));
    mount("d9");
    await heading();
    const open = screen.getByRole("button", { name: "문서 삭제" });

    await userEvent.click(open);
    const dialog = screen.getByRole("alertdialog");
    expect(within(dialog).getByRole("heading", { name: '"구매 승인 절차.pdf" 문서를 삭제할까요?' })).toBeTruthy();
    expect(within(dialog).getByText("삭제하면 이 문서는 바로 답변, 인용, 원문 보기에서 빠집니다. 지난 대화에서 이 문서를 인용한 답변은 다시 열 때 가려집니다. 화면에서 되돌릴 수 없습니다.")).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("button", { name: "취소" }));
    expect(document.activeElement).toBe(open);

    await userEvent.click(open);
    await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "문서 삭제" }));

    await waitFor(() => expect(server.requests.some((request) => request.method === "DELETE" && request.path.endsWith("/documents/d9/") && request.key)).toBe(true));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${ORG}/documents?folder=approval`));
  });

  it("keeps the dialog and says the delete failed", async () => {
    server.documents.push(doc({ id: "d8" }));
    mount("d8");
    await heading();
    server.fail("DELETE", "/documents/d8/", () => new Response("{}", { status: 500 }));
    await userEvent.click(screen.getByRole("button", { name: "문서 삭제" }));
    await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "문서 삭제" }));
    expect(await within(screen.getByRole("alertdialog")).findByText("문서를 삭제하지 못했습니다.")).toBeTruthy();
    expect(push).not.toHaveBeenCalled();
  });
});

describe("who and what can open it", () => {
  it("shows the neutral not-openable line with a safe link back for a document the admin cannot see", async () => {
    mount("nope");
    const title = await screen.findByRole("heading", { level: 1, name: "요청한 문서를 열 수 없습니다." });
    await waitFor(() => expect(document.activeElement).toBe(title));
    expect(screen.getByText("문서 목록에서 다시 선택해 주세요.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "문서 목록" }).getAttribute("href")).toBe(`/o/${ORG}/documents`);
  });

  it("offers a retry when the document could not be read for a connection reason", async () => {
    server.documents.push(doc({ id: "n1" }));
    server.fail("GET", "/documents/n1/", () => "network");
    mount("n1");
    expect(await screen.findByText("문서를 불러오지 못했습니다.")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    await heading();
  });

  it("does not open the screen for a MEMBER and never asks for the document", async () => {
    server.documents.push(doc({ id: "m1" }));
    mount("m1", "MEMBER");
    expect(await screen.findByRole("heading", { level: 1, name: "이 화면은 관리자만 사용할 수 있습니다." })).toBeTruthy();
    expect(screen.getByRole("link", { name: "질의로 돌아가기" })).toBeTruthy();
    expect(server.requests.some((request) => request.path.includes("/documents/m1"))).toBe(false);
  });

  it("blocks the screen for a demo account with the confirmed line and never asks for the document", async () => {
    server.documents.push(doc({ id: "m2" }));
    mount("m2", "DEMO");
    expect(await screen.findByRole("heading", { level: 1, name: "체험 계정에서는 관리 화면을 사용할 수 없습니다." })).toBeTruthy();
    expect(screen.getByText("질의 화면에서 질문해 보세요. 문서 권한 판정 결과는 평가 리포트에서 볼 수 있습니다.")).toBeTruthy();
    expect(server.requests.some((request) => request.path.includes("/documents/m2"))).toBe(false);
  });
});

describe("document states without a version yet", () => {
  it("shows a waiting-for-file document as such and offers no replace or delete", async () => {
    server.documents.push(doc({ id: "w1", lifecycle: "UPLOAD_PENDING", active_version: null, target_job: null }));
    mount("w1");
    await heading();
    expect(screen.getByText("파일 대기")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "원본 교체" })).toBeNull();
    expect(screen.queryByRole("button", { name: "문서 삭제" })).toBeNull();
  });
});
