import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DocumentView } from "@/lib/api/viewer";
import type { PdfDocumentHandle, RenderedPage } from "@/lib/pdf/pdf-document";
import { PdfViewer } from "./pdf-viewer";

const openPdf = vi.fn();
vi.mock("@/lib/pdf/pdf-document", () => ({ openPdf: (...args: unknown[]) => openPdf(...args) }));

const ORG = "11111111-1111-4111-8111-111111111111";
const DOC = "d0000000-0000-4000-8000-000000000001";
const VIEW: DocumentView = {
  document: { id: DOC, title: "구매 승인 절차", format: "pdf" },
  version: { id: "e0000000-0000-4000-8000-000000000001", version_no: 3 },
  viewer: "pdfjs",
  content_url: `/api/v1/organizations/${ORG}/documents/${DOC}/versions/e0000000-0000-4000-8000-000000000001/file/`,
  notice: null,
};
const RENDERED: RenderedPage = { width: 595, height: 842, scale: 1, naturalWidth: 595, naturalHeight: 842 };
const BBOX = { x0: 56, y0: 100, x1: 300, y1: 140 };
const fakePdf = (over: Partial<PdfDocumentHandle> = {}): PdfDocumentHandle => ({ numPages: 6, renderPage: vi.fn(async () => RENDERED), destroy: vi.fn(async () => undefined), ...over });
const props = { orgId: ORG, view: VIEW, onRefused: vi.fn(), onPositioned: vi.fn() };
const rendered = (pdf: PdfDocumentHandle) => vi.mocked(pdf.renderPage).mock.calls.map((call) => call[0]);

beforeEach(() => {
  openPdf.mockReset();
  props.onRefused.mockReset();
  props.onPositioned.mockReset();
});

describe("pdf.js 뷰어 (KH-S10, 세부 확정 24)", () => {
  it("opens the original from the content url the API gave and starts on the cited page with its highlight", async () => {
    const pdf = fakePdf();
    openPdf.mockResolvedValue(pdf);
    render(<PdfViewer {...props} locators={[{ kind: "page", page: 3, para: 2, bbox: BBOX }]} />);

    expect(await screen.findByText("3 / 6쪽")).toBeTruthy();
    expect(openPdf).toHaveBeenCalledWith(VIEW.content_url, expect.anything());
    await waitFor(() => expect(rendered(pdf)).toEqual([3]));
    expect(await screen.findAllByTestId("pdf-highlight")).toHaveLength(1);
    await waitFor(() => expect(props.onPositioned).toHaveBeenCalledTimes(1));
  });

  it("starts on page 1 without a highlight when nothing is cited (changed version, D67)", async () => {
    const pdf = fakePdf();
    openPdf.mockResolvedValue(pdf);
    render(<PdfViewer {...props} locators={[]} />);

    expect(await screen.findByText("1 / 6쪽")).toBeTruthy();
    await waitFor(() => expect(props.onPositioned).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId("pdf-highlight")).toBeNull();
  });

  it("turns pages with [이전 쪽] and [다음 쪽], disables the ends and draws the highlight only on its page", async () => {
    const pdf = fakePdf();
    openPdf.mockResolvedValue(pdf);
    render(<PdfViewer {...props} locators={[{ kind: "page", page: 2, para: 1, bbox: BBOX }]} />);
    await screen.findByText("2 / 6쪽");
    await screen.findByTestId("pdf-highlight");

    await userEvent.click(screen.getByRole("button", { name: "다음 쪽" }));
    expect(await screen.findByText("3 / 6쪽")).toBeTruthy();
    await waitFor(() => expect(rendered(pdf)).toEqual([2, 3]));
    expect(screen.queryByTestId("pdf-highlight")).toBeNull();
    expect(props.onPositioned).toHaveBeenCalledTimes(1); // 쪽을 넘겨도 포커스를 다시 옮기지 않는다

    await userEvent.click(screen.getByRole("button", { name: "이전 쪽" }));
    await userEvent.click(screen.getByRole("button", { name: "이전 쪽" }));
    expect(await screen.findByText("1 / 6쪽")).toBeTruthy();
    expect(screen.getByRole("button", { name: "이전 쪽" }).getAttribute("aria-disabled")).toBe("true");
    await userEvent.click(screen.getByRole("button", { name: "이전 쪽" }));
    expect(screen.getByText("1 / 6쪽")).toBeTruthy();
  });

  it("does not run past the last page", async () => {
    openPdf.mockResolvedValue(fakePdf({ numPages: 2 }));
    render(<PdfViewer {...props} locators={[{ kind: "page", page: 2, para: 1 }]} />);

    await screen.findByText("2 / 2쪽");
    const next = screen.getByRole("button", { name: "다음 쪽" });
    expect(next.getAttribute("aria-disabled")).toBe("true");
    await userEvent.click(next);
    expect(screen.getByText("2 / 2쪽")).toBeTruthy();
  });

  it("clamps a cited page that is past the end instead of showing nothing", async () => {
    openPdf.mockResolvedValue(fakePdf({ numPages: 2 }));
    render(<PdfViewer {...props} locators={[{ kind: "page", page: 9, para: 1, bbox: BBOX }]} />);
    expect(await screen.findByText("2 / 2쪽")).toBeTruthy();
  });

  it("treats a refused open or a refused range request as the same refusal", async () => {
    openPdf.mockRejectedValueOnce({ name: "ResponseException", status: 404 });
    const first = render(<PdfViewer {...props} locators={[]} />);
    await waitFor(() => expect(props.onRefused).toHaveBeenCalledTimes(1));
    first.unmount();

    openPdf.mockResolvedValue(fakePdf({ renderPage: vi.fn(async () => Promise.reject({ name: "ResponseException", status: 404 })) }));
    render(<PdfViewer {...props} locators={[]} />);
    await waitFor(() => expect(props.onRefused).toHaveBeenCalledTimes(2));
  });

  it("shows a retry for any other failure and opens again", async () => {
    openPdf.mockRejectedValueOnce(new Error("network")).mockResolvedValueOnce(fakePdf());
    render(<PdfViewer {...props} locators={[]} />);

    expect(await screen.findByText("원문을 불러오지 못했습니다.")).toBeTruthy();
    expect(props.onRefused).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText("1 / 6쪽")).toBeTruthy();
  });

  it("lets the document go when the screen closes, so no bytes stay in the page", async () => {
    const pdf = fakePdf();
    openPdf.mockResolvedValue(pdf);
    const view = render(<PdfViewer {...props} locators={[]} />);
    await screen.findByText("1 / 6쪽");

    view.unmount();

    await waitFor(() => expect(pdf.destroy).toHaveBeenCalledTimes(1));
  });
});
