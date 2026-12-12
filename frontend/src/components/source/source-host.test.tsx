import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskScreen } from "@/components/ask/ask-screen";
import { conversation, installServer, makeServer, turn, type Server } from "@/components/ask/ask-test-support";
import { resetCsrfToken } from "@/lib/api/client";
import { SessionProvider } from "@/lib/session";
import { navHistory } from "./nav-support";
import { SourcePanelHost } from "./source-host";
import { SourceAskProvider } from "./source-ask";
import { CHUNKS, ORG, RESULT, chunkCalls, installViewerServer, type ViewerServer } from "./source-test-support";

vi.mock("next/navigation", async () => (await import("./nav-support")).navMock);
vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: ReactNode }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));
vi.mock("@/lib/pdf/pdf-document", () => ({ openPdf: vi.fn() }));

const PATH = `/o/${ORG}/ask/c-1`;
let server: Server;
let viewer: ViewerServer;
let wide = true;

/** 질의 서버 가짜 위에 열람 API 가짜를 덧댄다. */
function install() {
  installServer(server);
  const base = globalThis.fetch;
  installViewerServer(viewer, (url, init) => (/\/chunks\//.test(url) ? null : (base as unknown as (u: string, i: RequestInit) => Promise<Response>)(url, init)));
}

function mount() {
  return render(
    <SessionProvider>
      <SourceAskProvider orgId={ORG} userId="7" role="MEMBER" conversations={{ reload: () => undefined }}>
        <div data-shell-root>
          <main>
            <AskScreen />
          </main>
          <SourcePanelHost />
        </div>
      </SourceAskProvider>
    </SessionProvider>,
  );
}

beforeEach(() => {
  resetCsrfToken();
  navHistory.push.mockClear();
  navHistory.replace.mockClear();
  navHistory.reset(PATH);
  wide = true;
  vi.stubGlobal("matchMedia", (query: string) => ({ media: query, matches: query.includes("1280") ? wide : false, addEventListener() {}, removeEventListener() {} }));
  server = makeServer();
  server.conversations["c-1"] = conversation("c-1", [turn("t1", { result: RESULT }), turn("t2", { question: "두 번째 질문", result: { ...RESULT, citations: RESULT.citations.slice(0, 1), answer: { blocks: [{ text: "두 번째 답입니다.", citation_ids: ["c1"] }] } } })]);
  viewer = { chunks: { ...CHUNKS }, calls: [] };
  install();
});
afterEach(() => vi.unstubAllGlobals());

const marker = (name: string | RegExp, index = 0) => screen.getAllByRole("button", { name })[index];
const panelTitle = () => screen.findByRole("heading", { level: 2, name: /^출처/ });
const search = () => new URL(navHistory.url, "http://x").searchParams;

describe("1280px 이상: 대화 옆 패널 (DR21, DR23)", () => {
  it("opens beside the conversation from a marker, with the address, the title focus and the open marker pressed", async () => {
    mount();
    await screen.findByText("발주서를 보내기 전에 요청 부서의 팀장 승인을 먼저 받아야 합니다.", { exact: false });

    await userEvent.click(marker("출처 1, 구매 승인 절차 2쪽"));

    const aside = await screen.findByRole("complementary", { name: "출처 패널" });
    expect(search().get("source")).toBe("t1.c1");
    const title = await panelTitle();
    expect(title.textContent).toBe("출처 1/3");
    await waitFor(() => expect(document.activeElement).toBe(title));
    expect(await within(aside).findByText(/제3조\(사전 승인\)/)).toBeTruthy();
    expect(marker("출처 1, 구매 승인 절차 2쪽").getAttribute("aria-pressed")).toBe("true");
    expect(screen.queryByRole("dialog", { name: /출처/ })).toBeNull();
  });

  it("opens from the source list as well and returns focus to that list item on close", async () => {
    mount();
    await screen.findAllByRole("button", { name: /출처 2, 거래처 관리 매뉴얼/ });
    const listItem = screen.getAllByRole("button", { name: "출처 2, 거래처 관리 매뉴얼, v2 · 3. 거래처 등록" })[0];

    await userEvent.click(listItem);
    await within(await screen.findByRole("complementary", { name: "출처 패널" })).findByText(/신규 거래처는 등록 신청서/);
    expect(search().get("source")).toBe("t1.c2");

    await userEvent.click(screen.getByRole("button", { name: "출처 패널 닫기" }));
    await waitFor(() => expect(screen.queryByRole("complementary")).toBeNull());
    expect(document.activeElement).toBe(listItem);
    expect(search().get("source")).toBeNull();
  });

  it("closes with Esc from inside the panel and with the browser back button, restoring the marker focus", async () => {
    mount();
    const first = (await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[0];
    await userEvent.click(first);
    await screen.findByRole("complementary");

    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("complementary")).toBeNull());
    expect(document.activeElement).toBe(first);

    await userEvent.click(first);
    await screen.findByRole("complementary");
    act(() => navHistory.back());
    await waitFor(() => expect(screen.queryByRole("complementary")).toBeNull());
  });

  it("moves between the sources of the answer with previous and next by replacing the address", async () => {
    mount();
    await userEvent.click((await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[0]);
    await screen.findByText(/제3조\(사전 승인\)/);

    await userEvent.click(screen.getByRole("button", { name: "다음 출처" }));

    expect(await screen.findByText(/신규 거래처는 등록 신청서/)).toBeTruthy();
    expect(search().get("source")).toBe("t1.c2");
    expect((await panelTitle()).textContent).toBe("출처 2/3");
    expect(navHistory.push).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(marker("출처 2, 거래처 관리 매뉴얼 3. 거래처 등록").getAttribute("aria-pressed")).toBe("true"));
  });

  it("moves focus to the panel title when another marker is pressed while the panel is already open, but not when previous or next is pressed", async () => {
    mount();
    await userEvent.click((await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[0]);
    const title = await panelTitle();
    await screen.findByText(/제3조\(사전 승인\)/);

    await userEvent.click(screen.getByRole("button", { name: "다음 출처" }));
    await screen.findByText(/신규 거래처는 등록 신청서/);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "다음 출처" }));

    await userEvent.click(marker("출처 3, 경비 지침 14~15줄"));
    await screen.findByText("출장비는 출장 종료 후 정산한다.");
    expect(document.activeElement).toBe(title);
  });

  it("opens a panel that is already in the address once the conversation has loaded", async () => {
    navHistory.reset(`${PATH}?source=t1.c3`);
    mount();

    expect(await screen.findByRole("complementary", { name: "출처 패널" })).toBeTruthy();
    expect(await screen.findByText("출장비는 출장 종료 후 정산한다.")).toBeTruthy();
    expect((await panelTitle()).textContent).toBe("출처 3/3");
  });

  it("drops a source it cannot resolve without opening anything: unknown turn, unknown citation", async () => {
    navHistory.reset(`${PATH}?source=t9.c1`);
    const first = mount();
    await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" });
    await waitFor(() => expect(search().get("source")).toBeNull());
    expect(screen.queryByRole("complementary")).toBeNull();
    first.unmount();

    navHistory.reset(`${PATH}?source=t1.c9`);
    mount();
    await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" });
    await waitFor(() => expect(search().get("source")).toBeNull());
    expect(screen.queryByRole("complementary")).toBeNull();
  });

  it("drops a source whose answer was hidden when the conversation was reopened", async () => {
    server.conversations["c-1"] = conversation("c-1", [turn("t1", { hidden: true, result: null }), turn("t2", { question: "둘째", result: RESULT })]);
    navHistory.reset(`${PATH}?source=t1.c1`);
    mount();

    await screen.findByText("이 답변은 지금 확인할 수 없습니다");
    await waitFor(() => expect(search().get("source")).toBeNull());
    expect(screen.queryByRole("complementary")).toBeNull();
  });
});

describe("권한이 철회되면 (DR9, 같은 대화의 이전 답 포함)", () => {
  it("hides the evidence, shows only the one line, and turns that answer's marker and list item into 확인 불가 without the name", async () => {
    viewer.chunks["k-pdf"] = "refused";
    mount();
    await userEvent.click((await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[0]);

    const aside = await screen.findByRole("complementary", { name: "출처 패널" });
    expect(await within(aside).findByText("이 근거는 지금 확인할 수 없습니다")).toBeTruthy();
    expect(within(aside).queryByText("구매 승인 절차")).toBeNull();
    await waitFor(() => expect(screen.getAllByRole("button", { name: "출처 1, 확인 불가" }).length).toBeGreaterThanOrEqual(2));
    // 첫 답의 표식과 목록만 바뀌고 같은 문서를 인용한 둘째 답은 그대로다
    expect(screen.getAllByRole("button", { name: /출처 1, 구매 승인 절차/ })).toHaveLength(2);
    expect(screen.queryByText("모든 문장을 원문 인용으로 확인했습니다", { selector: "p" })).toBeTruthy(); // 둘째 답의 표기는 남는다
  });

  it("an earlier answer of the same conversation follows the same rule when opened later", async () => {
    mount();
    await userEvent.click((await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[1]); // 둘째 답
    await screen.findByText(/제3조\(사전 승인\)/);

    viewer.chunks["k-pdf"] = "refused";
    await userEvent.click((await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[0]); // 이전 답을 다시 연다

    expect(await screen.findByText("이 근거는 지금 확인할 수 없습니다")).toBeTruthy();
    expect(chunkCalls(viewer).length).toBe(2);
  });

  it("re-opening the same marker after access was revoked asks again and is refused (no cached evidence)", async () => {
    mount();
    const first = (await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[0];
    await userEvent.click(first);
    await screen.findByText(/제3조\(사전 승인\)/);
    await userEvent.click(screen.getByRole("button", { name: "출처 패널 닫기" }));
    await waitFor(() => expect(screen.queryByRole("complementary")).toBeNull());
    expect(document.querySelector("[data-evidence]")).toBeNull(); // 닫은 패널에 근거 글이 남지 않는다

    viewer.chunks["k-pdf"] = "refused";
    await userEvent.click(first);

    expect(await screen.findByText("이 근거는 지금 확인할 수 없습니다")).toBeTruthy();
    expect(chunkCalls(viewer)).toHaveLength(2);
    expect(document.querySelector("[data-evidence]")).toBeNull();
  });
});

describe("1280px 미만: 덮는 층 (DR21, DR28)", () => {
  beforeEach(() => {
    wide = false;
  });

  it("is a modal dialog named by its title, with the page behind inert, and Esc closes it back to the marker", async () => {
    mount();
    const first = (await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[0];
    await userEvent.click(first);

    const dialog = await screen.findByRole("dialog", { name: "출처 1/3" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    await within(dialog).findByText(/제3조\(사전 승인\)/);
    expect(screen.getByRole("main").hasAttribute("inert")).toBe(true);
    expect(document.activeElement).toBe(within(dialog).getByRole("heading", { level: 2 }));
    expect(screen.queryByRole("complementary")).toBeNull();

    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.getByRole("main").hasAttribute("inert")).toBe(false));
    expect(search().get("source")).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(first));
  });

  it("takes the whole width below 768px (the sheet class overrides the 400px panel width)", async () => {
    mount();
    await userEvent.click((await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[0]);

    const dialog = await screen.findByRole("dialog", { name: "출처 1/3" });
    expect(dialog.className).toContain("max-md:w-full");
  });

  it("removes the evidence from the page after the sheet has closed", async () => {
    mount();
    await userEvent.click((await screen.findAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }))[0]);
    await screen.findByText(/제3조\(사전 승인\)/);
    await userEvent.click(screen.getByRole("button", { name: "출처 패널 닫기" }));

    await waitFor(() => expect(document.querySelector("[data-evidence]")).toBeNull(), { timeout: 2000 });
  });
});
