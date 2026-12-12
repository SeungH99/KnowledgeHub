import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { PdfDocumentHandle, RenderedPage } from "@/lib/pdf/pdf-document";
import { PdfPage } from "./pdf-page";

const RENDERED: RenderedPage = { width: 595, height: 842, scale: 1, naturalWidth: 595, naturalHeight: 842 };
function fakeDoc(over: Partial<PdfDocumentHandle> = {}): PdfDocumentHandle {
  return { numPages: 6, renderPage: vi.fn(async () => RENDERED), destroy: vi.fn(async () => undefined), ...over };
}
const base = { label: "구매 승인 절차 원문 2쪽", highlightLabel: "근거 문단", onRefused: () => undefined, onFailed: () => undefined };

describe("PdfPage (pdf.js 한 쪽 + 근거 강조)", () => {
  it("renders the requested page and exposes the text layer instead of hiding the page as an image", async () => {
    const doc = fakeDoc();
    render(<PdfPage doc={doc} pageNumber={2} {...base} />);

    await waitFor(() => expect(doc.renderPage).toHaveBeenCalled());
    expect(vi.mocked(doc.renderPage).mock.calls[0][0]).toBe(2);
    expect(screen.getByRole("group", { name: "구매 승인 절차 원문 2쪽" })).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("draws one highlight per bbox at the converted rectangle with a readable name, and none without bbox", async () => {
    const doc = fakeDoc();
    const { rerender } = render(<PdfPage doc={doc} pageNumber={2} {...base} highlights={[{ x0: 56, y0: 100, x1: 300, y1: 140 }]} />);

    const mark = await screen.findByTestId("pdf-highlight");
    expect(mark.style.left).toBe("56px");
    expect(mark.style.top).toBe("100px");
    expect(mark.style.width).toBe("244px");
    expect(mark.style.height).toBe("40px");
    expect(mark.textContent).toBe("근거 문단");

    rerender(<PdfPage doc={doc} pageNumber={2} {...base} highlights={[]} />);
    expect(screen.queryByTestId("pdf-highlight")).toBeNull();
  });

  it("scales the highlight with the page it was rendered at", async () => {
    const doc = fakeDoc({ renderPage: vi.fn(async () => ({ width: 297.5, height: 421, scale: 0.5, naturalWidth: 595, naturalHeight: 842 })) });
    render(<PdfPage doc={doc} pageNumber={1} {...base} highlights={[{ x0: 56, y0: 100, x1: 300, y1: 140 }]} />);

    const mark = await screen.findByTestId("pdf-highlight");
    expect(mark.style.left).toBe("28px");
    expect(mark.style.top).toBe("50px");
    expect(mark.style.width).toBe("122px");
  });

  it("announces a finished page only after the highlight is in the DOM, so the caller can scroll to it", async () => {
    let seen: number | null = null;
    render(<PdfPage doc={fakeDoc()} pageNumber={2} {...base} highlights={[{ x0: 56, y0: 100, x1: 300, y1: 140 }]} onRendered={() => (seen = document.querySelectorAll("[data-testid='pdf-highlight']").length)} />);

    await waitFor(() => expect(seen).toBe(1));
  });

  it("asks for the readable minimum scale and lets the page scroll inside a focusable box", async () => {
    const doc = fakeDoc();
    render(<PdfPage doc={doc} pageNumber={2} {...base} />);

    await waitFor(() => expect(doc.renderPage).toHaveBeenCalled());
    const options = vi.mocked(doc.renderPage).mock.calls[0][2];
    expect(options).toMatchObject({ minScale: 1.25 });
    const box = screen.getByRole("group", { name: "구매 승인 절차 원문 2쪽" });
    expect(box.getAttribute("tabindex")).toBe("0");
    expect(box.className).toContain("overflow-auto");
  });

  it("caps the box height only when asked (the panel), so the full document screen keeps one scroll", async () => {
    const { rerender } = render(<PdfPage doc={fakeDoc()} pageNumber={2} {...base} />);
    expect(screen.getByRole("group").className).not.toContain("max-h-");
    rerender(<PdfPage doc={fakeDoc()} pageNumber={2} {...base} capHeight />);
    expect(screen.getByRole("group").className).toContain("max-h-[70dvh]");
  });

  function withBoxWidth(width: number, run: () => Promise<void>) {
    const original = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");
    Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => width });
    return run().finally(() => {
      if (original) Object.defineProperty(HTMLElement.prototype, "clientWidth", original);
      else delete (HTMLElement.prototype as unknown as Record<string, unknown>).clientWidth;
    });
  }

  it("scrolls the first highlight to the centre of the box after the page is drawn", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    await withBoxWidth(1000, async () => {
      render(<PdfPage doc={fakeDoc()} pageNumber={2} {...base} highlights={[{ x0: 56, y0: 100, x1: 300, y1: 140 }, { x0: 56, y0: 300, x1: 300, y1: 340 }]} />);

      await screen.findAllByTestId("pdf-highlight");
      await waitFor(() => expect(scroll).toHaveBeenCalledTimes(1));
      expect(scroll).toHaveBeenCalledWith({ block: "center", inline: "center" });
      expect(scroll.mock.contexts[0]).toBe(screen.getAllByTestId("pdf-highlight")[0]);
    });
  });

  it("aligns a highlight that is wider than the box to its left edge so its text starts in view instead of being cut on both sides", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    await withBoxWidth(200, async () => {
      render(<PdfPage doc={fakeDoc()} pageNumber={2} {...base} highlights={[{ x0: 56, y0: 100, x1: 300, y1: 140 }]} />);

      await screen.findAllByTestId("pdf-highlight");
      await waitFor(() => expect(scroll).toHaveBeenCalledWith({ block: "center", inline: "start" }));
    });
  });

  it("does not scroll when there is nothing to highlight", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    const doc = fakeDoc();
    render(<PdfPage doc={doc} pageNumber={2} {...base} />);
    await waitFor(() => expect(doc.renderPage).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(scroll).not.toHaveBeenCalled();
  });

  it("reports a refused range request (404) as a refusal and anything else as a failure", async () => {
    const onRefused = vi.fn();
    const onFailed = vi.fn();
    const refused = fakeDoc({ renderPage: vi.fn(async () => Promise.reject({ name: "ResponseException", status: 404 })) });
    const { unmount } = render(<PdfPage doc={refused} pageNumber={2} {...base} onRefused={onRefused} onFailed={onFailed} />);
    await waitFor(() => expect(onRefused).toHaveBeenCalledTimes(1));
    expect(onFailed).not.toHaveBeenCalled();
    unmount();

    const broken = fakeDoc({ renderPage: vi.fn(async () => Promise.reject(new Error("boom"))) });
    render(<PdfPage doc={broken} pageNumber={2} {...base} onRefused={onRefused} onFailed={onFailed} />);
    await waitFor(() => expect(onFailed).toHaveBeenCalledTimes(1));
    expect(onRefused).toHaveBeenCalledTimes(1);
  });

  it("does not report a render that was cancelled by a page change", async () => {
    const onFailed = vi.fn();
    let reject!: (reason: unknown) => void;
    const doc = fakeDoc({
      renderPage: vi.fn((page: number, _target, _width, signal?: AbortSignal) =>
        page === 1
          ? new Promise<RenderedPage>((_, fail) => {
              reject = fail;
              signal?.addEventListener("abort", () => fail(new DOMException("Aborted", "AbortError")));
            })
          : Promise.resolve(RENDERED),
      ),
    });
    const { rerender } = render(<PdfPage doc={doc} pageNumber={1} {...base} onFailed={onFailed} />);
    rerender(<PdfPage doc={doc} pageNumber={2} {...base} onFailed={onFailed} />);
    await waitFor(() => expect(vi.mocked(doc.renderPage).mock.calls.map((call) => call[0])).toEqual([1, 2]));
    reject(new DOMException("late", "AbortError"));
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(onFailed).not.toHaveBeenCalled();
  });
});
