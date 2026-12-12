import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AskTurn } from "@/components/ask/ask-model";
import { resetCsrfToken } from "@/lib/api/client";
import type { PdfDocumentHandle, RenderedPage } from "@/lib/pdf/pdf-document";
import { SourcePanel } from "./source-panel";
import { resolveSource } from "./source-model";
import { CHUNKS, DOC_MD, DOC_PDF, ORG, RESULT, VER_PDF, chunkCalls, installViewerServer, type ViewerServer } from "./source-test-support";

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: ReactNode }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));
const openPdf = vi.fn();
vi.mock("@/lib/pdf/pdf-document", () => ({ openPdf: (...args: unknown[]) => openPdf(...args) }));

const TURN: AskTurn = { key: "t1", turnId: "t1", question: "q", scope: { kind: "none" }, resend: { question: "q" }, scopeFolderId: null, body: { kind: "done", result: RESULT, live: false } };
const RENDERED: RenderedPage = { width: 595, height: 842, scale: 1, naturalWidth: 595, naturalHeight: 842 };
function fakePdf(over: Partial<PdfDocumentHandle> = {}): PdfDocumentHandle {
  return { numPages: 6, renderPage: vi.fn(async () => RENDERED), destroy: vi.fn(async () => undefined), ...over };
}

let server: ViewerServer;
beforeEach(() => {
  resetCsrfToken();
  openPdf.mockReset();
  server = { chunks: { ...CHUNKS }, calls: [] };
  installViewerServer(server);
});
afterEach(() => vi.unstubAllGlobals());

function mount(citationId = "c1", over: Partial<Parameters<typeof SourcePanel>[0]> = {}) {
  const source = resolveSource([TURN], `t1.${citationId}`)!;
  const props = { orgId: ORG, source, nonce: 0, onGo: vi.fn(), onClose: vi.fn(), onAvailability: vi.fn(), ...over };
  const view = render(<SourcePanel {...props} />);
  return { ...view, props, again: (next: Partial<typeof props>) => view.rerender(<SourcePanel {...props} {...next} />) };
}

describe("KH-S06 근거 패널: 순서와 내용 (DR3, DR33)", () => {
  it("shows the sentence, then name · version · location, then the evidence, then the buttons, after asking the server again", async () => {
    mount("c1");

    const passage = await screen.findByText(/제3조\(사전 승인\)/);
    expect(chunkCalls(server)).toEqual([`GET /api/v1/organizations/${ORG}/chunks/k-pdf/`]);
    const sentence = screen.getByText(/발주서를 보내기 전에 요청 부서의 팀장 승인을 먼저 받아야 합니다\./);
    const meta = screen.getByText("v1 · 2쪽");
    const openDoc = screen.getByRole("link", { name: "문서 화면에서 열기" });
    const openOriginal = screen.getByRole("button", { name: "원문 열기" });
    const before = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(before(sentence, screen.getByText("구매 승인 절차"))).toBe(true);
    expect(before(meta, passage)).toBe(true);
    expect(before(passage, openDoc)).toBe(true);
    expect(before(openDoc, openOriginal)).toBe(true);
    expect(within(openDoc).queryByRole("img", { hidden: true })).toBeNull();
    expect(openDoc.querySelector("svg")).toBeNull();
  });

  it("titles the panel '출처 1/3' with previous, next and close at the right end", async () => {
    mount("c1");

    expect(screen.getByRole("heading", { level: 2, name: "출처 1/3" })).toBeTruthy();
    const names = within(screen.getByRole("heading", { level: 2 }).parentElement!).getAllByRole("button").map((button) => button.getAttribute("aria-label"));
    expect(names).toEqual(["이전 출처", "다음 출처", "출처 패널 닫기"]);
    await screen.findByText(/제3조/);
  });

  it("keeps the cited name and location in muted text with a skeleton while it re-asks, and shows no buttons yet", async () => {
    let release!: () => void;
    installViewerServer(server, (url) =>
      url.includes("/chunks/") ? new Promise<Response>((resolve) => { release = () => resolve(new Response(JSON.stringify(CHUNKS["k-pdf"]), { status: 200 })); }) : null,
    );
    mount("c1");

    const meta = screen.getByText("v1 · 2쪽");
    expect(meta.className).toContain("text-text-muted");
    expect(meta.parentElement?.className ?? "").not.toMatch(/opacity/);
    expect(screen.getByText("구매 승인 절차").className).not.toMatch(/opacity/);
    expect(screen.getByText("확인 중")).toBeTruthy();
    expect(document.querySelector("[aria-busy='true']")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "문서 화면에서 열기" })).toBeNull();
    expect(screen.queryByRole("button", { name: "원문 열기" })).toBeNull();

    await act(async () => release());
    await screen.findByRole("link", { name: "문서 화면에서 열기" });
    expect(document.querySelector("[aria-busy='true']")).toBeNull();
  });

  it("links to the read-only document screen with the cited version and every cited location of the fresh chunk", async () => {
    mount("c1");

    const link = (await screen.findByRole("link", { name: "문서 화면에서 열기" })) as HTMLAnchorElement;
    const url = new URL(link.getAttribute("href")!, "http://x");
    expect(url.pathname).toBe(`/o/${ORG}/view/${DOC_PDF}`);
    expect(url.searchParams.get("version_id")).toBe(VER_PDF);
    expect(url.searchParams.getAll("loc").map((raw) => JSON.parse(raw).para)).toEqual([1, 2]);
  });

  it("offers [원문 열기] for PDF only", async () => {
    const { unmount } = mount("c2");
    await screen.findByRole("link", { name: "문서 화면에서 열기" });
    expect(screen.queryByRole("button", { name: "원문 열기" })).toBeNull();
    unmount();

    mount("c3");
    await screen.findByRole("link", { name: "문서 화면에서 열기" });
    expect(screen.queryByRole("button", { name: "원문 열기" })).toBeNull();
  });

  it("shows a section as its paragraphs and a text range with line numbers from the cited start line", async () => {
    const { unmount } = mount("c2");
    await screen.findByText(/신규 거래처는 등록 신청서/);
    expect(screen.getByText("v2 · 3. 거래처 등록")).toBeTruthy();
    unmount();

    mount("c3");
    await screen.findByText("출장비는 출장 종료 후 정산한다.");
    const gutters = Array.from(document.querySelectorAll("[data-gutter]")).map((node) => node.textContent);
    expect(gutters).toEqual(["14", "15"]);
    expect(screen.getByText("영수증은 정산 신청서에 첨부한다.")).toBeTruthy();
  });

  it("moves to the neighbouring source with previous and next, and disables the ends without removing them from the tab order", async () => {
    const { props } = mount("c1");
    await screen.findByText(/제3조/);

    const previous = screen.getByRole("button", { name: "이전 출처" });
    expect(previous.getAttribute("aria-disabled")).toBe("true");
    await userEvent.click(previous);
    expect(props.onGo).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "다음 출처" }));
    expect(props.onGo).toHaveBeenCalledWith(expect.objectContaining({ id: "c2" }));
  });

  it("closes with the close button", async () => {
    const { props } = mount("c1");
    await userEvent.click(screen.getByRole("button", { name: "출처 패널 닫기" }));
    expect(props.onClose).toHaveBeenCalledTimes(1);
    await screen.findByText(/제3조/);
  });
});

describe("권한 또는 버전 변경 (DR9)", () => {
  it("hides evidence, name and both buttons and says only that the evidence cannot be checked now when the chunk is refused", async () => {
    server.chunks["k-pdf"] = "refused";
    const { props } = mount("c1");

    expect(await screen.findByText("이 근거는 지금 확인할 수 없습니다")).toBeTruthy();
    expect(screen.queryByText("구매 승인 절차")).toBeNull();
    expect(screen.queryByText(/제3조/)).toBeNull();
    expect(screen.queryByText(/발주서를 보내기 전에/)).toBeNull();
    expect(screen.queryByRole("link", { name: "문서 화면에서 열기" })).toBeNull();
    expect(screen.queryByRole("button", { name: "원문 열기" })).toBeNull();
    expect(props.onAvailability).toHaveBeenLastCalledWith(false);
    // 이전·다음으로 다른 출처를 볼 수는 있다
    expect(screen.getByRole("button", { name: "다음 출처" })).toBeTruthy();
  });

  it("treats a chunk that now belongs to another version as gone, whatever the answer remembers", async () => {
    server.chunks["k-pdf"] = { ...CHUNKS["k-pdf"], version: { id: "e9999999-0000-4000-8000-000000000009", version_no: 2 } };
    mount("c1");

    expect(await screen.findByText("이 근거는 지금 확인할 수 없습니다")).toBeTruthy();
    expect(screen.queryByText(/제3조/)).toBeNull();
  });

  it("reports availability to the answer once the chunk is confirmed", async () => {
    const { props } = mount("c1");
    await screen.findByText(/제3조/);
    expect(props.onAvailability).toHaveBeenLastCalledWith(true);
  });

  it("asks again on every open: access revoked between two opens gives the refusal the second time", async () => {
    const first = mount("c1");
    await screen.findByText(/제3조/);

    server.chunks["k-pdf"] = "refused";
    first.again({ nonce: 1 });

    expect(await screen.findByText("이 근거는 지금 확인할 수 없습니다")).toBeTruthy();
    expect(chunkCalls(server)).toHaveLength(2);
    expect(screen.queryByText(/제3조/)).toBeNull();
  });

  it("a server error is not a refusal: it shows a retry that asks again", async () => {
    server.chunks["k-pdf"] = "error";
    const { props } = mount("c1");

    expect(await screen.findByText("근거를 불러오지 못했습니다.")).toBeTruthy();
    expect(props.onAvailability).not.toHaveBeenCalled();
    expect(screen.queryByText("이 근거는 지금 확인할 수 없습니다")).toBeNull();

    server.chunks["k-pdf"] = CHUNKS["k-pdf"];
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText(/제3조/)).toBeTruthy();
  });
});

describe("세션 만료(401)는 접근 거절이 아니다", () => {
  it("keeps the answer's marker available and offers a retry that works once the session is back (first load)", async () => {
    server.chunks["k-pdf"] = "unauthorized";
    const { props } = mount("c1");

    expect(await screen.findByText("근거를 불러오지 못했습니다.")).toBeTruthy();
    expect(screen.queryByText("이 근거는 지금 확인할 수 없습니다")).toBeNull();
    expect(props.onAvailability).not.toHaveBeenCalled();

    server.chunks["k-pdf"] = CHUNKS["k-pdf"];
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText(/제3조/)).toBeTruthy();
    expect(props.onAvailability).toHaveBeenLastCalledWith(true);
  });

  it("keeps the evidence and shows the original-failed line when the re-check before [원문 열기] gets 401, then retries", async () => {
    openPdf.mockResolvedValue(fakePdf());
    const { props } = mount("c1");
    await screen.findByText(/제3조/);
    server.chunks["k-pdf"] = "unauthorized";

    await userEvent.click(screen.getByRole("button", { name: "원문 열기" }));

    expect(await screen.findByText("원문을 불러오지 못했습니다.")).toBeTruthy();
    expect(screen.getByText(/제3조/)).toBeTruthy();
    expect(screen.queryByText("이 근거는 지금 확인할 수 없습니다")).toBeNull();
    expect(props.onAvailability).not.toHaveBeenCalledWith(false);

    server.chunks["k-pdf"] = CHUNKS["k-pdf"];
    await userEvent.click(screen.getByRole("button", { name: "원문 다시 시도" }));
    expect(await screen.findByRole("heading", { level: 3, name: "원문 2쪽" })).toBeTruthy();
  });

  it("treats a 401 on a range request as a failed original, not a hidden one, and retries", async () => {
    openPdf.mockResolvedValueOnce(fakePdf({ renderPage: vi.fn(async () => Promise.reject({ name: "ResponseException", status: 401 })) })).mockResolvedValueOnce(fakePdf());
    const { props } = mount("c1");
    await screen.findByText(/제3조/);

    await userEvent.click(screen.getByRole("button", { name: "원문 열기" }));

    expect(await screen.findByText("원문을 불러오지 못했습니다.")).toBeTruthy();
    expect(screen.getByText(/제3조/)).toBeTruthy();
    expect(props.onAvailability).not.toHaveBeenCalledWith(false);
    await userEvent.click(screen.getByRole("button", { name: "원문 다시 시도" }));
    expect(await screen.findByRole("heading", { level: 3, name: "원문 2쪽" })).toBeTruthy();
  });
});

describe("근거 문단 페이드 (200ms, DESIGN.md Motion)", () => {
  it("fades the passage in when the source changes but not when the same source is opened again", async () => {
    const first = mount("c1");
    const passage = await screen.findByText(/제3조\(사전 승인\)/);
    expect(passage.closest("[data-evidence]")?.className).toContain("animate-evidence-in");

    first.again({ nonce: 1 });
    const again = await screen.findByText(/제3조\(사전 승인\)/);
    await waitFor(() => expect(chunkCalls(server)).toHaveLength(2));
    expect(again.closest("[data-evidence]")?.className).not.toContain("animate-evidence-in");

    first.again({ nonce: 1, source: resolveSource([TURN], "t1.c2")! });
    const other = await screen.findByText(/신규 거래처는 등록 신청서/);
    expect(other.closest("[data-evidence]")?.className).toContain("animate-evidence-in");
  });
});

describe("원문 열기 (PDF, DR22)", () => {
  it("re-checks the citation first, then shows the page with the bbox highlight and a way back", async () => {
    const pdf = fakePdf();
    openPdf.mockResolvedValue(pdf);
    mount("c1");
    await screen.findByText(/제3조/);

    await userEvent.click(screen.getByRole("button", { name: "원문 열기" }));

    expect(await screen.findByRole("heading", { level: 3, name: "원문 2쪽" })).toBeTruthy();
    expect(chunkCalls(server)).toHaveLength(2); // 열기 직전 다시 확인
    expect(openPdf).toHaveBeenCalledWith(CHUNKS["k-pdf"].file_url, expect.anything());
    const marks = await screen.findAllByTestId("pdf-highlight");
    expect(vi.mocked(pdf.renderPage).mock.calls[0][0]).toBe(2);
    expect(marks).toHaveLength(2);
    expect(screen.queryByText(/제3조/)).toBeNull(); // 원문 뷰어가 패널 본문을 대신한다
    expect(document.activeElement).toBe(screen.getByRole("heading", { level: 3, name: "원문 2쪽" }));

    await userEvent.click(screen.getByRole("button", { name: "근거로 돌아가기" }));
    expect(await screen.findByText(/제3조/)).toBeTruthy();
    await waitFor(() => expect(pdf.destroy).toHaveBeenCalledTimes(1));
  });

  it("hides everything and goes to the title when the re-check is refused, without opening the file", async () => {
    mount("c1");
    await screen.findByText(/제3조/);
    server.chunks["k-pdf"] = "refused";

    await userEvent.click(screen.getByRole("button", { name: "원문 열기" }));

    expect(await screen.findByText("이 근거는 지금 확인할 수 없습니다")).toBeTruthy();
    expect(openPdf).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "원문 열기" })).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("heading", { level: 2 })));
  });

  it("keeps the evidence and offers [원문 다시 시도] when only the original fails", async () => {
    openPdf.mockRejectedValueOnce(new Error("network")).mockResolvedValueOnce(fakePdf());
    mount("c1");
    await screen.findByText(/제3조/);

    await userEvent.click(screen.getByRole("button", { name: "원문 열기" }));

    expect(await screen.findByText("원문을 불러오지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("근거 문단은 위에 그대로 있습니다. 다시 시도해 주세요.")).toBeTruthy();
    expect(screen.getByText(/제3조/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "문서 화면에서 열기" })).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "원문 다시 시도" }));
    expect(await screen.findByRole("heading", { level: 3, name: "원문 2쪽" })).toBeTruthy();
    expect(screen.queryByText("원문을 불러오지 못했습니다.")).toBeNull();
  });

  it("hides the panel content when a range request is refused while reading (access revoked)", async () => {
    openPdf.mockResolvedValue(fakePdf({ renderPage: vi.fn(async () => Promise.reject({ name: "ResponseException", status: 404 })) }));
    const { props } = mount("c1");
    await screen.findByText(/제3조/);

    await userEvent.click(screen.getByRole("button", { name: "원문 열기" }));

    expect(await screen.findByText("이 근거는 지금 확인할 수 없습니다")).toBeTruthy();
    expect(screen.queryByTestId("pdf-highlight")).toBeNull();
    expect(screen.queryByText(/제3조/)).toBeNull();
    expect(props.onAvailability).toHaveBeenLastCalledWith(false);
  });

  it("a refusal while opening the file is the same hidden state", async () => {
    openPdf.mockRejectedValue({ name: "ResponseException", status: 404 });
    mount("c1");
    await screen.findByText(/제3조/);

    await userEvent.click(screen.getByRole("button", { name: "원문 열기" }));

    expect(await screen.findByText("이 근거는 지금 확인할 수 없습니다")).toBeTruthy();
  });

  it("highlights nothing and still opens the page when the locator has no bbox", async () => {
    server.chunks["k-pdf"] = { ...CHUNKS["k-pdf"], locator: { kind: "page", page: 2, para: 1 }, blocks: [{ block_index: 0, text: "제3조 본문", locator: { kind: "page", page: 2, para: 1 } }] };
    openPdf.mockResolvedValue(fakePdf());
    mount("c1");
    await screen.findByText(/제3조/);

    await userEvent.click(screen.getByRole("button", { name: "원문 열기" }));

    await screen.findByRole("heading", { level: 3, name: "원문 2쪽" });
    await waitFor(() => expect(openPdf).toHaveBeenCalled());
    expect(screen.queryByTestId("pdf-highlight")).toBeNull();
  });

  it("only marks the cited page: a block on another page is not drawn", async () => {
    server.chunks["k-pdf"] = {
      ...CHUNKS["k-pdf"],
      blocks: [
        { block_index: 0, text: "가", locator: { kind: "page", page: 2, para: 9, bbox: PDF_BBOX_1 } },
        { block_index: 1, text: "나", locator: { kind: "page", page: 3, para: 1, bbox: PDF_BBOX_1 } },
      ],
    };
    openPdf.mockResolvedValue(fakePdf());
    mount("c1");
    await screen.findByText("가");

    await userEvent.click(screen.getByRole("button", { name: "원문 열기" }));

    expect(await screen.findAllByTestId("pdf-highlight")).toHaveLength(1);
  });
});

const PDF_BBOX_1 = { x0: 10, y0: 10, x1: 20, y1: 20 };
void DOC_MD;
