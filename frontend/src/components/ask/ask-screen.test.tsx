import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { ANSWERED, ORG, WITHHELD, citation, completeStream, conversation, installServer, json, liveStream, makeServer, mountAsk, problem, sse, turn, type Server } from "./ask-test-support";

const push = vi.fn();
const replace = vi.fn();
const nav = { pathname: `/o/${ORG}/ask`, search: "" };
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  usePathname: () => nav.pathname,
  useSearchParams: () => new URLSearchParams(nav.search),
}));
vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a>,
}));

let server: Server;
let replaceState: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  resetCsrfToken();
  push.mockReset();
  replace.mockReset();
  nav.pathname = `/o/${ORG}/ask`;
  nav.search = "";
  turnCount = 0;
  server = makeServer();
  installServer(server);
  replaceState = vi.spyOn(window.history, "replaceState");
  vi.stubGlobal("matchMedia", (query: string) => ({ media: query, matches: false, addEventListener() {}, removeEventListener() {} }));
});
afterEach(() => {
  replaceState.mockRestore();
  vi.unstubAllGlobals();
});

const field = () => screen.getByRole("textbox", { name: "질문" }) as HTMLTextAreaElement;
const polite = () => screen.getAllByRole("status")[0];
const alertRegion = () => screen.getAllByRole("alert").find((node) => node.className.includes("sr-only"))!;
async function ask(text: string) {
  await userEvent.type(field(), `${text}{Enter}`);
}
let turnCount = 0;
/** 호출마다 다른 턴 ID를 내는 첫 이벤트(같은 ID가 두 번 오면 서로 다른 턴이 같은 턴으로 보인다). */
const newTurn = () => sse("turn", { conversation_id: "c-new", turn_id: `t-${(turnCount += 1)}` });

describe("첫 화면 (DR7, DR35, 세부 확정 2)", () => {
  it("shows the intro, the example questions and the visible top-level folders", async () => {
    mountAsk();

    expect(screen.getByRole("heading", { level: 1, name: "내가 볼 수 있는 사내 규정에 근거해 답합니다" })).toBeTruthy();
    expect(await screen.findByRole("button", { name: "발주 전에 어떤 승인이 필요한가요?" })).toBeTruthy();
    const folders = await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    expect(within(folders).getAllByRole("button").map((button) => button.textContent)).toEqual(["구매 규정", "경비"]);
  });

  it("puts an example question into the composer and moves focus there without sending", async () => {
    mountAsk();

    await userEvent.click(await screen.findByRole("button", { name: "견적은 몇 곳에서 받아야 하나요?" }));

    expect(field().value).toBe("견적은 몇 곳에서 받아야 하나요?");
    expect(document.activeElement).toBe(field());
    expect(server.queries).toEqual([]);
  });

  it("sends an unedited example question with its seed id and an edited one as text", async () => {
    server.query = () => completeStream(newTurn(), sse("result", ANSWERED));
    mountAsk();
    await userEvent.click(await screen.findByRole("button", { name: "견적은 몇 곳에서 받아야 하나요?" }));
    await userEvent.type(field(), "{Enter}");
    await waitFor(() => expect(server.queries).toHaveLength(1));
    expect(server.queries[0]).toEqual({ seed_question_id: "s2" });
  });

  it("sends an edited example question as plain text, not as the seed", async () => {
    server.query = () => completeStream(newTurn(), sse("result", ANSWERED));
    mountAsk();
    await userEvent.click(await screen.findByRole("button", { name: "견적은 몇 곳에서 받아야 하나요?" }));

    await userEvent.type(field(), " 급할 때는요?{Enter}");

    await waitFor(() => expect(server.queries).toHaveLength(1));
    expect(server.queries[0]).toEqual({ question: "견적은 몇 곳에서 받아야 하나요? 급할 때는요?" });
  });

  it("fills only the scope chip when a folder chip is pressed, and does not send", async () => {
    mountAsk();

    await userEvent.click(within(await screen.findByRole("group", { name: "볼 수 있는 폴더" })).getByRole("button", { name: "경비" }));

    expect(screen.getByRole("button", { name: "범위: 경비" })).toBeTruthy();
    expect(server.queries).toEqual([]);
    expect(document.activeElement).toBe(field());
  });

  it("with no visible folder says there are no documents yet and hides the examples", async () => {
    server.folders = [];
    mountAsk();

    expect(await screen.findByText("아직 볼 수 있는 문서가 없습니다.")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "예시 질문" })).toBeNull();
    expect(field()).toBeTruthy();
    expect(screen.queryByRole("link", { name: "문서 관리" })).toBeNull();
  });

  it("offers the 문서 관리 link only to an ADMIN in that state", async () => {
    server.folders = [];
    mountAsk({ isAdmin: true });

    expect((await screen.findByRole("link", { name: "문서 관리" })).getAttribute("href")).toBe(`/o/${ORG}/documents`);
  });
});

describe("공개 시연 안내 (DR14)", () => {
  it("shows the one-line suggestion to a demo account only, without any remaining count", async () => {
    const { unmount } = mountAsk({ role: "DEMO" });
    expect(await screen.findByText("같은 질문을 영업팀으로 해 보세요")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/남은/);
    unmount();

    mountAsk({ role: "MEMBER" });
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    expect(screen.queryByText("같은 질문을 영업팀으로 해 보세요")).toBeNull();
  });
});

describe("질문하기 (DR6, DR10, DR19)", () => {
  it("shows the question at once, locks the composer, follows the stages, then shows the answer and unlocks", async () => {
    const live = liveStream();
    server.query = () => live.response();
    const { reload } = mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("발주 전에 어떤 승인이 필요한가요?");

    expect(await screen.findByRole("heading", { name: "발주 전에 어떤 승인이 필요한가요?" })).toBeTruthy();
    expect(field().readOnly).toBe(true);
    expect(field().placeholder).toBe("답변이 끝나면 질문할 수 있습니다.");
    expect(screen.queryByRole("heading", { name: "내가 볼 수 있는 사내 규정에 근거해 답합니다" })).toBeNull();

    act(() => live.push(newTurn() + sse("stage", { stage: "searching", label: "근거 검색" })));
    await waitFor(() => expect(polite().textContent).toBe("근거 검색 중"));
    act(() => live.push(sse("stage", { stage: "generating", label: "답변 작성" })));
    await waitFor(() => expect(polite().textContent).toBe("답변 작성 중"));
    const items = within(screen.getByRole("list", { name: "진행 단계" })).getAllByRole("listitem");
    expect(items[0].textContent).toContain("완료");
    expect(items[1].getAttribute("aria-current")).toBe("step");

    act(() => live.push(sse("result", ANSWERED)));
    expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
    expect(polite().textContent).toBe("답변이 도착했습니다. 출처 2개.");
    expect(field().readOnly).toBe(false);
    expect(reload).toHaveBeenCalled();
  });

  it("sends the question, the conversation and no history; a follow-up carries the conversation id", async () => {
    server.query = () => completeStream(newTurn(), sse("result", ANSWERED));
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("첫 질문");
    await waitFor(() => expect(field().readOnly).toBe(false));
    await ask("그 승인은 누가 하나요?");

    await waitFor(() => expect(server.queries).toHaveLength(2));
    expect(server.queries[0]).toEqual({ question: "첫 질문" });
    expect(server.queries[1]).toEqual({ question: "그 승인은 누가 하나요?", conversation_id: "c-new" });
  });

  it("puts the new conversation in the address bar without leaving the screen", async () => {
    server.query = () => completeStream(newTurn(), sse("result", ANSWERED));
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("첫 질문");

    await waitFor(() => expect(replaceState).toHaveBeenCalledWith(null, "", `/o/${ORG}/ask/c-new`));
    expect(push).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
  });

  it("refuses a blank question with the confirmed line and sends nothing", async () => {
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await userEvent.type(field(), "   {Enter}");

    expect(screen.getAllByRole("alert").some((node) => node.textContent === "질문을 입력해 주세요.")).toBe(true);
    expect(server.queries).toEqual([]);
  });

  it("refuses 501 characters with the count and sends nothing", async () => {
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await userEvent.click(field());
    await userEvent.paste("가".repeat(501));
    await userEvent.type(field(), "{Enter}");

    expect(screen.getAllByRole("alert").some((node) => node.textContent === "질문은 500자까지 쓸 수 있습니다. 지금 501자입니다.")).toBe(true);
    expect(server.queries).toEqual([]);
  });

  it("clears the input error once the user types again", async () => {
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await userEvent.type(field(), "  {Enter}");

    await userEvent.type(field(), "가");

    expect(screen.getAllByRole("alert").some((node) => node.textContent === "질문을 입력해 주세요.")).toBe(false);
  });

  it("announces the first line of an evidence_only or withheld band instead of the answer sentence", async () => {
    server.query = () => completeStream(newTurn(), sse("result", WITHHELD));
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("모르는 질문");

    await waitFor(() => expect(polite().textContent).toBe("현재 접근 가능한 자료에서 답변의 근거를 확인하지 못했습니다"));
  });

  it("retries a transient evidence_only in a new answer slot with the same question and scope", async () => {
    const evidence = { query_id: "q", status: "evidence_only", reason: "PROVIDER_TIMEOUT", message: "x", answer: null, citations: [], evidence: [citation("e1", "경비 지침", "3쪽")], retrieval_path: "hybrid", decided_at: "2026-12-12T09:30:00Z" };
    let count = 0;
    server.query = () => completeStream(newTurn(), sse("result", count++ === 0 ? evidence : ANSWERED));
    mountAsk();
    await userEvent.click(within(await screen.findByRole("group", { name: "볼 수 있는 폴더" })).getByRole("button", { name: "경비" }));
    await ask("출장비 정산 기한은?");
    await userEvent.click(await screen.findByRole("button", { name: "다시 시도" }));

    await waitFor(() => expect(server.queries).toHaveLength(2));
    expect(server.queries[1]).toEqual({ question: "출장비 정산 기한은?", conversation_id: "c-new", scope_folder_id: "f-expense" });
    expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
    expect(screen.getAllByRole("heading", { name: "출장비 정산 기한은?" })).toHaveLength(2);
  });
});

describe("범위 (DR42, 세부 확정 1, 3)", () => {
  async function pickFolder(name: string) {
    await userEvent.click(screen.getByRole("button", { name: /^범위: / }));
    const dialog = await screen.findByRole("dialog", { name: "질문 범위 고르기" });
    await userEvent.click(await within(dialog).findByText(name));
    await userEvent.click(within(dialog).getByRole("button", { name: "범위로 정하기" }));
  }

  it("starts with 범위: 볼 수 있는 모든 문서", async () => {
    mountAsk();

    expect(screen.getByRole("button", { name: "범위: 볼 수 있는 모든 문서" })).toBeTruthy();
  });

  it("picks a folder in the picker, sends scope_folder_id and shows 범위 in the bubble line", async () => {
    server.query = () => completeStream(newTurn(), sse("result", ANSWERED));
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await pickFolder("구매 규정");
    expect(screen.getByRole("button", { name: "범위: 구매 규정" })).toBeTruthy();

    await ask("발주 전에 어떤 승인이 필요한가요?");

    await waitFor(() => expect(server.queries[0]).toEqual({ question: "발주 전에 어떤 승인이 필요한가요?", scope_folder_id: "f-purchasing" }));
    expect(await screen.findByText("구매 규정에서 찾음")).toBeTruthy();
  });

  it("keeps the scope for the next question, and 범위 지우기 sends the next one without it", async () => {
    server.query = () => completeStream(newTurn(), sse("result", ANSWERED));
    mountAsk();
    await userEvent.click(within(await screen.findByRole("group", { name: "볼 수 있는 폴더" })).getByRole("button", { name: "구매 규정" }));
    await ask("첫 질문");
    await waitFor(() => expect(field().readOnly).toBe(false));
    expect(screen.getByRole("button", { name: "범위: 구매 규정" })).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "범위 지우기" }));
    expect(screen.getByRole("button", { name: "범위: 볼 수 있는 모든 문서" })).toBeTruthy();
    await ask("둘째 질문");

    await waitFor(() => expect(server.queries).toHaveLength(2));
    expect(server.queries[1]).toEqual({ question: "둘째 질문", conversation_id: "c-new" });
    expect(screen.getByText("구매 규정에서 찾음")).toBeTruthy();
  });

  it("answers a withheld result in a scope with [범위 넓혀 다시 묻기]: clears the scope and sends the same question again", async () => {
    let count = 0;
    server.query = () => completeStream(newTurn(), sse("result", count++ === 0 ? WITHHELD : ANSWERED));
    mountAsk();
    await userEvent.click(within(await screen.findByRole("group", { name: "볼 수 있는 폴더" })).getByRole("button", { name: "경비" }));
    await ask("임원 법인카드 한도는 얼마인가요?");

    await userEvent.click(await screen.findByRole("button", { name: "범위 넓혀 다시 묻기" }));

    await waitFor(() => expect(server.queries).toHaveLength(2));
    expect(server.queries[1]).toEqual({ question: "임원 법인카드 한도는 얼마인가요?", conversation_id: "c-new" });
    expect(screen.getByRole("button", { name: "범위: 볼 수 있는 모든 문서" })).toBeTruthy();
    expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
  });

  it("offers no widen button for a withheld result without a scope", async () => {
    server.query = () => completeStream(newTurn(), sse("result", WITHHELD));
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("모르는 질문");

    await screen.findAllByText("현재 접근 가능한 자료에서 답변의 근거를 확인하지 못했습니다");
    expect(screen.queryByRole("button", { name: "범위 넓혀 다시 묻기" })).toBeNull();
  });

  it("fills the chip from ?folder= with the folder's name, never its id", async () => {
    nav.search = "folder=f-expense";
    mountAsk();

    expect(await screen.findByRole("button", { name: "범위: 경비" })).toBeTruthy();
    expect(document.body.textContent).not.toContain("f-expense");
  });

  it("ignores a ?folder= it cannot see: the chip stays on 모든 문서 and shows no id", async () => {
    nav.search = "folder=f-hidden";
    mountAsk();

    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    expect(screen.getByRole("button", { name: "범위: 볼 수 있는 모든 문서" })).toBeTruthy();
    expect(document.body.textContent).not.toContain("f-hidden");
  });
});

describe("실패 (DR10, DR26)", () => {
  it("429 GENERATION_IN_PROGRESS: the confirmed band in the answer slot, the question stays, no action", async () => {
    server.query = () => problem(429, { code: "RATE_LIMITED", reason: "GENERATION_IN_PROGRESS" });
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("출장비 정산 기한은 언제인가요?");

    expect(await screen.findByText("이전 질문의 답변을 만드는 중입니다.")).toBeTruthy();
    expect(screen.getByText("그 답변이 끝난 뒤 다시 질문해 주세요.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "출장비 정산 기한은 언제인가요?" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "다시 시도" })).toBeNull();
    expect(field().readOnly).toBe(false);
    expect(screen.getAllByRole("alert").some((node) => node.textContent?.includes("이전 질문의 답변을 만드는 중입니다."))).toBe(true);
  });

  it("a missing example question (404) is a plain request failure: the screen, the address and the conversation stay", async () => {
    server.query = () => problem(404, { code: "NOT_FOUND" });
    mountAsk();
    await userEvent.click(await screen.findByRole("button", { name: "견적은 몇 곳에서 받아야 하나요?" }));

    await userEvent.type(field(), "{Enter}");

    expect(await screen.findByText("요청을 처리하지 못했습니다.")).toBeTruthy();
    expect(screen.queryByText("대화를 찾을 수 없습니다.")).toBeNull();
    expect(screen.getByRole("heading", { name: "견적은 몇 곳에서 받아야 하나요?" })).toBeTruthy();
    expect(replaceState).not.toHaveBeenCalled();
  });

  it("a 404 for a follow-up with a plain question means the conversation is gone: first screen, question back in the composer", async () => {
    let count = 0;
    server.query = () => (count++ === 0 ? completeStream(newTurn(), sse("result", ANSWERED)) : problem(404, { code: "NOT_FOUND" }));
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("첫 질문");
    await waitFor(() => expect(field().readOnly).toBe(false));

    await ask("둘째 질문");

    expect(await screen.findByText("대화를 찾을 수 없습니다.")).toBeTruthy();
    expect(field().value).toBe("둘째 질문");
  });

  it("a 404 for a follow-up that used an example question asks the server which one is missing: a live conversation means the example is", async () => {
    let count = 0;
    server.query = () => (count++ === 0 ? completeStream(newTurn(), sse("result", WITHHELD)) : problem(404, { code: "NOT_FOUND" }));
    server.conversations["c-new"] = conversation("c-new", [turn("t-1")]);
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("첫 질문");
    await waitFor(() => expect(field().readOnly).toBe(false));
    await userEvent.click((await screen.findAllByRole("button", { name: "견적은 몇 곳에서 받아야 하나요?" }))[0]);

    await userEvent.type(field(), "{Enter}");

    expect(await screen.findByText("요청을 처리하지 못했습니다.")).toBeTruthy();
    expect(screen.queryByText("대화를 찾을 수 없습니다.")).toBeNull();
  });

  it("429 APP_RATE_LIMITED has its own line", async () => {
    server.query = () => problem(429, { code: "RATE_LIMITED", reason: "APP_RATE_LIMITED" });
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("질문");

    expect(await screen.findByText("지금은 질문을 받을 수 없습니다.")).toBeTruthy();
  });

  it("403 CSRF refusal: 요청을 처리하지 못했습니다", async () => {
    server.query = () => problem(403, { code: "ROLE_REQUIRED" });
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("질문");

    expect(await screen.findByText("요청을 처리하지 못했습니다.")).toBeTruthy();
  });

  it("error event SEARCH_UNAVAILABLE: 검색 실패 band, and [다시 시도] sends the same question again in the same slot", async () => {
    let count = 0;
    server.query = () =>
      count++ === 0
        ? completeStream(newTurn(), sse("error", { code: "SEARCH_UNAVAILABLE", request_id: "r1", title: "t", detail: "d" }))
        : completeStream(newTurn(), sse("result", ANSWERED));
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("거래처 등록에 필요한 서류는?");
    expect(await screen.findByText("근거를 찾다가 문제가 생겼습니다.")).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));

    expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
    expect(screen.getAllByRole("heading", { name: "거래처 등록에 필요한 서류는?" })).toHaveLength(1);
    expect(server.queries[1]).toEqual({ question: "거래처 등록에 필요한 서류는?", conversation_id: "c-new" });
  });

  it("a stream that ends without a result is a network failure: [대화 다시 불러오기] reloads the saved conversation, no [다시 시도]", async () => {
    server.query = () => completeStream(newTurn());
    server.conversations["c-new"] = conversation("c-new", [turn("t-new", { question: "발주 취소도 승인이 필요한가요?" })]);
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("발주 취소도 승인이 필요한가요?");
    expect(await screen.findByText("서버와 연결이 끊겼습니다.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "다시 시도" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "대화 다시 불러오기" }));

    expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
    expect(screen.queryByText("서버와 연결이 끊겼습니다.")).toBeNull();
    expect(server.queries).toHaveLength(1);
  });

  it("a connection that dies mid-stream is the same failure", async () => {
    server.query = () =>
      new Response(new ReadableStream<Uint8Array>({ start(c) { c.enqueue(new TextEncoder().encode(newTurn())); setTimeout(() => c.error(new TypeError("net")), 5); } }), { status: 200 });
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("질문");

    expect(await screen.findByText("서버와 연결이 끊겼습니다.")).toBeTruthy();
  });

  it("when the request never reached the server for a new conversation, offers [다시 시도] instead (nothing was saved)", async () => {
    server.query = () => {
      throw new TypeError("failed to fetch");
    };
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("질문");

    expect(await screen.findByText("서버와 연결이 끊겼습니다.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "대화 다시 불러오기" })).toBeNull();
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeTruthy();
  });

  it("aborts the running request when the user starts a new conversation", async () => {
    const live = liveStream();
    server.query = (_body, signal) => {
      live.setSignal(signal);
      return live.response();
    };
    const { rerenderAsk } = mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("질문");
    act(() => live.push(newTurn()));
    await waitFor(() => expect(replaceState).toHaveBeenCalled());

    // 주소가 대화로 바뀐 뒤 [새 대화]로 /ask에 돌아온다.
    nav.pathname = `/o/${ORG}/ask/c-new`;
    rerenderAsk();
    nav.pathname = `/o/${ORG}/ask`;
    rerenderAsk();

    await waitFor(() => expect(live.aborted).toBe(true));
    expect(await screen.findByRole("heading", { name: "내가 볼 수 있는 사내 규정에 근거해 답합니다" })).toBeTruthy();
    expect(field().readOnly).toBe(false);
  });

  it("aborts when the user leaves the ask screen", async () => {
    const live = liveStream();
    server.query = (_body, signal) => {
      live.setSignal(signal);
      return live.response();
    };
    const { rerenderAsk, unmount } = mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("질문");
    act(() => live.push(newTurn()));
    void rerenderAsk;

    unmount();

    await waitFor(() => expect(live.aborted).toBe(true));
  });
});

describe("세션 만료 제자리 로그인 (DR11)", () => {
  it("opens the dialog instead of leaving, puts the question back in the composer and does not send again", async () => {
    server.query = () => problem(401, { code: "AUTH_REQUIRED" });
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("긴급 구매는 사후 승인이 되나요?");

    const dialog = await screen.findByRole("dialog", { name: "로그인이 만료되었습니다." });
    expect(within(dialog).getByText("다시 로그인하면 쓰던 질문이 입력창에 남아 있습니다. 자동으로 보내지는 않습니다.")).toBeTruthy();
    expect(document.activeElement).toBe(within(dialog).getByLabelText(/비밀번호/));
    expect(screen.queryByRole("heading", { name: "긴급 구매는 사후 승인이 되나요?" })).toBeNull();
    expect(replace).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("dialog", { name: "로그인이 만료되었습니다." })).toBeTruthy();
    expect(server.queries).toHaveLength(1);
  });

  it("offers a way out to the login screen that remembers where we were", async () => {
    server.query = () => problem(401, { code: "AUTH_REQUIRED" });
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("질문");

    const link = await screen.findByRole("link", { name: "로그인 화면으로" });

    expect(link.getAttribute("href")).toBe(`/login?next=${encodeURIComponent(`/o/${ORG}/ask`)}`);
  });
});

describe("제자리 로그인 뒤", () => {
  async function expire() {
    server.query = () => problem(401, { code: "AUTH_REQUIRED" });
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("긴급 구매는 사후 승인이 되나요?");
    return screen.findByRole("dialog", { name: "로그인이 만료되었습니다." });
  }

  it("closes the dialog for the same user, keeps the question in the composer and does not send it again", async () => {
    const dialog = await expire();
    await userEvent.type(within(dialog).getByLabelText(/로그인 ID/), "kim.buyer");
    await userEvent.type(within(dialog).getByLabelText(/비밀번호/), "pw{Enter}");

    await waitFor(() => expect(screen.queryByRole("dialog", { name: "로그인이 만료되었습니다." })).toBeNull());
    expect(server.logins).toEqual([{ username: "kim.buyer", password: "pw" }]);
    expect(field().value).toBe("긴급 구매는 사후 승인이 되나요?");
    expect(server.queries).toHaveLength(1);
    expect(push).not.toHaveBeenCalled();
  });

  it("keeps the dialog and says the login failed when the password is wrong", async () => {
    const dialog = await expire();
    server.login = () => problem(401, { code: "AUTH_REQUIRED" });
    await userEvent.type(within(dialog).getByLabelText(/로그인 ID/), "kim.buyer");
    await userEvent.type(within(dialog).getByLabelText(/비밀번호/), "wrong{Enter}");

    expect(await within(dialog).findByText("로그인하지 못했습니다.")).toBeTruthy();
    expect(screen.getByRole("dialog", { name: "로그인이 만료되었습니다." })).toBeTruthy();
    expect((within(dialog).getByLabelText(/비밀번호/) as HTMLInputElement).value).toBe("");
  });

  it("clears the screen and goes to the other account's first screen when a different user logs in", async () => {
    const dialog = await expire();
    server.login = () => json({ user_id: "99", user: { display_name: "박지수" }, organizations: [{ id: ORG, name: "새봄유통", role: "MEMBER" }] });
    await userEvent.type(within(dialog).getByLabelText(/로그인 ID/), "park");
    await userEvent.type(within(dialog).getByLabelText(/비밀번호/), "pw{Enter}");

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${ORG}/ask`));
    expect(field().value).toBe("");
  });
});

describe("다시 연 대화 (DR1-2, DR42, 세부 확정 4)", () => {
  beforeEach(() => {
    nav.pathname = `/o/${ORG}/ask/c1`;
  });

  it("opens the conversation by id and shows each turn with its own scope line, a masked answer and the unknown scope sentence", async () => {
    server.conversations.c1 = conversation("c1", [
      turn("t1", { question: "발주 전에 어떤 승인이 필요한가요?", scope: { folder_id: "f-purchasing", name: "구매 규정" } }),
      turn("t2", { question: "사후 승인은 언제까지 받아야 하나요?", scope: { folder_id: null, name: null }, hidden: true, result: null }),
      turn("t3", { question: "거래처 등록에 필요한 서류는?", status: "pending", result: null }),
      turn("t4", { question: "출장비 정산 기한", status: "failed", result: null }),
    ]);
    mountAsk();

    expect(await screen.findByText("구매 규정에서 찾음")).toBeTruthy();
    expect(screen.getByText("범위를 지정한 질문")).toBeTruthy();
    expect(screen.getByText("이 답변은 지금 확인할 수 없습니다")).toBeTruthy();
    expect(screen.getByText("작성 중")).toBeTruthy();
    expect(screen.getByText("답변을 만들지 못했습니다")).toBeTruthy();
    // 가린 답은 본문과 인용이 없다. 그 턴 article에는 출처 목록이 없다.
    const masked = screen.getByRole("article", { name: "사후 승인은 언제까지 받아야 하나요?" });
    expect(within(masked).queryByRole("button")).toBeNull();
    // 폴더 ID와 이름 사본이 어디에도 없다.
    expect(document.body.textContent).not.toContain("f-purchasing");
  });

  it("locks the composer while the conversation is still loading, so a question sent early cannot cancel the load", async () => {
    server.conversations.c1 = conversation("c1", [turn("t1")]);
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    const base = globalThis.fetch;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (/\/conversations\/c1\/$/.test(url)) await gate;
      return base(url, init);
    }));
    mountAsk();
    await screen.findByLabelText("대화를 불러오는 중");

    expect(field().readOnly).toBe(true);
    await userEvent.type(field(), "너무 이른 질문{Enter}");
    expect(server.queries).toEqual([]);

    release();
    expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
    expect(screen.queryByLabelText("대화를 불러오는 중")).toBeNull();
    expect(field().readOnly).toBe(false);
  });

  it("starts the scope chip with no scope even when turns had one", async () => {
    server.conversations.c1 = conversation("c1", [turn("t1", { scope: { folder_id: "f-purchasing", name: "구매 규정" } })]);
    mountAsk();

    await screen.findByText("구매 규정에서 찾음");

    expect(screen.getByRole("button", { name: "범위: 볼 수 있는 모든 문서" })).toBeTruthy();
  });

  it("locks the composer while a turn is still being written, and unlocks when polling shows it finished", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      server.conversations.c1 = conversation("c1", [turn("t3", { status: "pending", result: null })]);
      mountAsk();
      await screen.findByText("작성 중");
      expect(field().readOnly).toBe(true);

      server.conversations.c1 = conversation("c1", [turn("t3")]);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100);
      });

      expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
      expect(field().readOnly).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it("rereads the sidebar list only when polling shows a turn changed, not on every 5 second tick", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      server.conversations.c1 = conversation("c1", [turn("t3", { status: "pending", result: null })]);
      const reload = vi.fn();
      mountAsk({ reload });
      await screen.findByText("작성 중");

      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100);
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100);
      });
      expect(reload).not.toHaveBeenCalled();

      server.conversations.c1 = conversation("c1", [turn("t3")]);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100);
      });
      await screen.findByText("발주 전에 팀장 승인이 필요합니다.");
      expect(reload).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("sends a follow-up to this conversation", async () => {
    server.conversations.c1 = conversation("c1", [turn("t1")]);
    server.query = () => completeStream(sse("turn", { conversation_id: "c1", turn_id: "t2" }), sse("result", ANSWERED));
    mountAsk();
    await screen.findByText("발주 전에 팀장 승인이 필요합니다.");

    await ask("그 승인은 누가 하나요?");

    await waitFor(() => expect(server.queries[0]).toEqual({ question: "그 승인은 누가 하나요?", conversation_id: "c1" }));
  });

  it("says the conversation was not found for a missing, deleted or foreign id, and shows the first screen", async () => {
    mountAsk();

    expect(await screen.findByText("대화를 찾을 수 없습니다.")).toBeTruthy();
    expect(screen.getByText("삭제되었거나 주소가 잘못되었을 수 있습니다. 새 대화를 시작하거나 지난 대화에서 골라 주세요.")).toBeTruthy();
    expect(await screen.findByRole("heading", { name: "내가 볼 수 있는 사내 규정에 근거해 답합니다" })).toBeTruthy();
  });

  it("says it could not load the conversation on a server error and reads again on retry", async () => {
    let fail = true;
    server.conversations.c1 = conversation("c1", [turn("t1")]);
    const base = globalThis.fetch;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => (fail && /\/conversations\/c1\/$/.test(url) ? problem(500, { code: "INTERNAL_ERROR" }) : base(url, init))));
    mountAsk();
    expect(await screen.findByText("대화를 불러오지 못했습니다.")).toBeTruthy();

    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "다시 불러오기" }));

    expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
  });

  it("shows [범위 넓혀 다시 묻기] for a reopened withheld turn that had a scope", async () => {
    server.conversations.c1 = conversation("c1", [turn("t1", { scope: { folder_id: null, name: null }, result: { query_id: "q", status: "withheld", reason: "NO_ALLOWED_EVIDENCE", message: "고정", answer: null, citations: [], evidence: [] } })]);
    server.query = () => completeStream(sse("turn", { conversation_id: "c1", turn_id: "t2" }), sse("result", ANSWERED));
    mountAsk();

    await userEvent.click(await screen.findByRole("button", { name: "범위 넓혀 다시 묻기" }));

    await waitFor(() => expect(server.queries[0]).toEqual({ question: "발주 전에 어떤 승인이 필요한가요?", conversation_id: "c1" }));
  });
});

describe("계정이 바뀔 때 (체험 계정 전환, 다른 사용자로 로그인)", () => {
  const NEW_FOLDERS = [
    { id: "root", parent_id: null, name: "한빛유통", has_children: true },
    { id: "f-hanbit", parent_id: "root", name: "한빛 공통 규정", has_children: false },
  ];

  it("drops the previous account's folder chips, example questions, draft and scope and reads the new account's", async () => {
    const { rerenderAsk } = mountAsk({ userId: "7" });
    await userEvent.click(within(await screen.findByRole("group", { name: "볼 수 있는 폴더" })).getByRole("button", { name: "경비" }));
    await userEvent.type(field(), "쓰다 만 질문");
    expect(screen.getByRole("button", { name: "범위: 경비" })).toBeTruthy();

    server.folders = NEW_FOLDERS;
    server.seeds = [{ id: "n1", text: "한빛 새 예시 질문" }];
    rerenderAsk({ userId: "8" });

    const chips = await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    expect(within(chips).getAllByRole("button").map((button) => button.textContent)).toEqual(["한빛 공통 규정"]);
    expect(await screen.findByRole("button", { name: "한빛 새 예시 질문" })).toBeTruthy();
    expect(document.body.textContent).not.toContain("구매 규정");
    expect(document.body.textContent).not.toContain("경비");
    expect(field().value).toBe("");
    expect(screen.getByRole("button", { name: "범위: 볼 수 있는 모든 문서" })).toBeTruthy();
  });

  it("does not show the previous account's folders in the scope picker either", async () => {
    const { rerenderAsk } = mountAsk({ userId: "7" });
    await userEvent.click(await screen.findByRole("button", { name: "범위: 볼 수 있는 모든 문서" }));
    await screen.findByText("구매 규정", { selector: "[role=treeitem] span" });
    await userEvent.click(screen.getByRole("button", { name: "취소" }));

    server.folders = NEW_FOLDERS;
    rerenderAsk({ userId: "8" });
    await userEvent.click(await screen.findByRole("button", { name: "범위: 볼 수 있는 모든 문서" }));

    const dialog = await screen.findByRole("dialog", { name: "질문 범위 고르기" });
    expect(await within(dialog).findByText("한빛 공통 규정")).toBeTruthy();
    expect(within(dialog).queryByText("구매 규정")).toBeNull();
  });

  it("clears a conversation that belonged to the previous account", async () => {
    server.query = () => completeStream(newTurn(), sse("result", ANSWERED));
    const { rerenderAsk } = mountAsk({ userId: "7" });
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("첫 질문");
    await screen.findByText("발주 전에 팀장 승인이 필요합니다.");

    rerenderAsk({ userId: "8" });

    await waitFor(() => expect(screen.queryByText("발주 전에 팀장 승인이 필요합니다.")).toBeNull());
    expect(screen.queryByRole("heading", { name: "첫 질문" })).toBeNull();
  });
});

describe("React StrictMode (next dev는 효과를 두 번 돌린다)", () => {
  it("opens /ask/{id} directly and leaves the skeleton", async () => {
    nav.pathname = `/o/${ORG}/ask/c1`;
    server.conversations.c1 = conversation("c1", [turn("t1")]);
    mountAsk({ strict: true });

    expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
    expect(screen.queryByLabelText("대화를 불러오는 중")).toBeNull();
    expect(field().readOnly).toBe(false);
  });

  it("fills the scope chip from ?folder=", async () => {
    nav.search = "folder=f-expense";
    mountAsk({ strict: true });

    expect(await screen.findByRole("button", { name: "범위: 경비" })).toBeTruthy();
  });

  it("still asks, answers and puts the new conversation in the address", async () => {
    server.query = () => completeStream(newTurn(), sse("result", ANSWERED));
    mountAsk({ strict: true });
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });

    await ask("첫 질문");

    expect(await screen.findByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
    await waitFor(() => expect(replaceState).toHaveBeenCalledWith(null, "", `/o/${ORG}/ask/c-new`));
  });
});

describe("인용 확장 지점", () => {
  it("does nothing yet when a marker is pressed (the source panel is a later issue) but the markers are real buttons", async () => {
    server.query = () => completeStream(newTurn(), sse("result", ANSWERED));
    mountAsk();
    await screen.findByRole("group", { name: "볼 수 있는 폴더" });
    await ask("질문");

    const marker = await screen.findByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" });
    await userEvent.click(marker);

    expect(push).not.toHaveBeenCalled();
    expect(marker.getAttribute("type")).toBe("button");
  });
});

describe("응답 모양 보호", () => {
  it("never shows a document title or id for a conversation the server returned masked", async () => {
    nav.pathname = `/o/${ORG}/ask/c1`;
    server.conversations.c1 = conversation("c1", [turn("t1", { hidden: true, result: null })]);
    mountAsk();

    await screen.findByText("이 답변은 지금 확인할 수 없습니다");

    expect(document.body.textContent).not.toContain("구매 승인 절차");
  });
});

void json;
