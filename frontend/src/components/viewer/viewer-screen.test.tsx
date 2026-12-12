import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OrgContext } from "@/components/app-shell/org-shell";
import { json, refused } from "@/components/source/source-test-support";
import type { Organization, Role, Session } from "@/lib/api/auth";
import { resetCsrfToken } from "@/lib/api/client";
import type { DocumentView } from "@/lib/api/viewer";
import type { PdfDocumentHandle, RenderedPage } from "@/lib/pdf/pdf-document";
import { ViewerScreen } from "./viewer-screen";

const openPdf = vi.fn();
vi.mock("@/lib/pdf/pdf-document", () => ({ openPdf: (...args: unknown[]) => openPdf(...args) }));
let search = "";
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(search), useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/x" }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: ReactNode }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

const ORG = "11111111-1111-4111-8111-111111111111";
const DOC = "d0000000-0000-4000-8000-000000000001";
const VER = "e0000000-0000-4000-8000-000000000001";
const OLD = "e0000000-0000-4000-8000-0000000000aa";
const RENDERED: RenderedPage = { width: 595, height: 842, scale: 1, naturalWidth: 595, naturalHeight: 842 };
const BBOX = { x0: 56, y0: 100, x1: 300, y1: 140 };
const loc = (locator: object) => `loc=${encodeURIComponent(JSON.stringify(locator))}`;

const PDF_VIEW: DocumentView = {
  document: { id: DOC, title: "구매 승인 절차.pdf", format: "pdf" },
  version: { id: VER, version_no: 3 },
  viewer: "pdfjs",
  content_url: `/api/v1/organizations/${ORG}/documents/${DOC}/versions/${VER}/file/`,
  notice: null,
};
let views: Record<string, DocumentView | "refused" | "error" | "bad-request">;
let calls: Array<{ url: string; init: RequestInit }>;
const pdf = (): PdfDocumentHandle => ({ numPages: 6, renderPage: vi.fn(async () => RENDERED), destroy: vi.fn(async () => undefined) });

beforeEach(() => {
  resetCsrfToken();
  openPdf.mockReset();
  openPdf.mockImplementation(async () => pdf());
  search = "";
  calls = [];
  views = { [DOC]: PDF_VIEW };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      const view = /\/documents\/([^/]+)\/view\/(\?.*)?$/.exec(url);
      if (!view) return json({});
      const found = views[view[1]];
      if (found === "error") return json({ code: "SERVER_ERROR" }, 500);
      if (found === "bad-request") return json({ code: "INVALID_INPUT" }, 400);
      return found && found !== "refused" ? json(found) : refused();
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

function mount(role: Role = "MEMBER", documentId = DOC) {
  const org: Organization = { id: ORG, name: "새봄유통", role };
  const session: Session = { user_id: "1", user: { display_name: "김서연" }, organizations: [org] };
  return render(
    <OrgContext.Provider value={{ org, session }}>
      <ViewerScreen documentId={documentId} />
    </OrgContext.Provider>,
  );
}

describe("KH-S10 열람 전용 문서 화면", () => {
  it("reads the view endpoint without any browser cache and shows a skeleton until it answers", async () => {
    search = `version_id=${VER}`;
    mount();

    expect(screen.getByRole("status", { name: "문서를 불러오는 중" })).toBeTruthy();
    expect(await screen.findByRole("heading", { level: 1, name: "구매 승인 절차.pdf" })).toBeTruthy();
    expect(calls[0].url).toBe(`/api/v1/organizations/${ORG}/documents/${DOC}/view/?version_id=${VER}`);
    expect(calls[0].init.cache).toBe("no-store");
  });

  it("shows the name, the current version and one location line, highlights the cited bbox on the cited page and focuses the title", async () => {
    search = `version_id=${VER}&${loc({ kind: "page", page: 2, para: 1, bbox: BBOX })}`;
    mount();

    const title = await screen.findByRole("heading", { level: 1 });
    expect(await screen.findByText("v3 · 2쪽")).toBeTruthy();
    expect(await screen.findByText("2 / 6쪽")).toBeTruthy();
    expect(await screen.findAllByTestId("pdf-highlight")).toHaveLength(1);
    await waitFor(() => expect(document.activeElement).toBe(title));
    expect(title.getAttribute("tabindex")).toBe("-1");
  });

  it("is read-only: no edit, upload, rename or delete control for any role", async () => {
    for (const role of ["MEMBER", "DEMO", "ADMIN"] as const) {
      const view = mount(role);
      await screen.findByRole("heading", { level: 1 });
      await screen.findByText("1 / 6쪽");
      const names = screen.queryAllByRole("button").map((button) => button.getAttribute("aria-label") ?? button.textContent);
      expect(names.filter((name) => /편집|올리기|이름|지우기|삭제|교체|재색인/.test(name ?? ""))).toEqual([]);
      view.unmount();
    }
  });

  it("shows the changed-version band with the API's sentence and no highlight, starting on page 1 (D67)", async () => {
    const message = "문서가 바뀌었습니다. 인용한 v2 대신 현재 v3을 보여 줍니다";
    views[DOC] = { ...PDF_VIEW, notice: { cited_version_no: 2, current_version_no: 3, message } };
    search = `version_id=${OLD}&${loc({ kind: "page", page: 2, para: 1, bbox: BBOX })}`;
    mount();

    expect(await screen.findByText(message)).toBeTruthy();
    expect(screen.getByText(message).closest("[role='status']")).toBeTruthy();
    expect(await screen.findByText("1 / 6쪽")).toBeTruthy();
    expect(screen.queryByTestId("pdf-highlight")).toBeNull();
    expect(screen.getByText("v3")).toBeTruthy();
    expect(screen.queryByText(/v3 · /)).toBeNull();
  });

  it("opens the sanitised HTML viewer for the html kind and keeps a clean switch for kinds it cannot show yet", async () => {
    views[DOC] = { ...PDF_VIEW, viewer: "html", document: { ...PDF_VIEW.document, format: "md", title: "경비 지침.md" }, content_url: `/api/v1/organizations/${ORG}/documents/${DOC}/view/content/` };
    const html = mount();
    expect(await screen.findByTitle("경비 지침.md")).toBeTruthy();
    expect(openPdf).not.toHaveBeenCalled();
    html.unmount();

    views[DOC] = { ...PDF_VIEW, viewer: "table_html" };
    mount();
    expect(await screen.findByText("이 형식은 아직 문서 화면에서 볼 수 없습니다.")).toBeTruthy();
  });

  it("opens without any highlight or location line when no version id was sent, even if the address carries a location", async () => {
    search = loc({ kind: "page", page: 2, para: 1, bbox: BBOX });
    mount();

    expect(await screen.findByText("1 / 6쪽")).toBeTruthy();
    expect(screen.queryByTestId("pdf-highlight")).toBeNull();
    expect(screen.getByText("v3")).toBeTruthy();
    expect(screen.queryByText(/v3 · /)).toBeNull();
  });

  it("does the same when the version id is not a UUID (it is dropped, so a location of an unknown version must not be drawn)", async () => {
    search = `version_id=not-a-uuid&${loc({ kind: "page", page: 2, para: 1, bbox: BBOX })}`;
    mount();

    expect(await screen.findByText("1 / 6쪽")).toBeTruthy();
    expect(screen.queryByTestId("pdf-highlight")).toBeNull();
    expect(screen.queryByText(/v3 · /)).toBeNull();
  });

  it("does not send a version id that is not a UUID", async () => {
    search = "version_id=not-a-uuid";
    mount();
    await screen.findByRole("heading", { level: 1 });
    expect(calls[0].url).toBe(`/api/v1/organizations/${ORG}/documents/${DOC}/view/`);
  });
});

describe("같은 응답: 열 수 없는 문서 (확장 D57)", () => {
  async function refusalText() {
    const heading = await screen.findByRole("heading", { level: 1, name: "요청한 문서를 열 수 없습니다." });
    return { text: heading.parentElement?.textContent, html: heading.parentElement?.innerHTML };
  }

  it("shows the same neutral state whether the document is missing, forbidden, deleted or unsaved, with no name or count", async () => {
    const seen: Array<string | undefined> = [];
    for (const [id, reason] of [["d-missing", "missing"], ["d-forbidden", "forbidden"], ["d-deleted", "deleted"]] as const) {
      views[id] = "refused";
      const view = mount("MEMBER", id);
      seen.push((await refusalText()).html);
      expect(screen.getByText("문서 목록에서 다시 선택해 주세요.")).toBeTruthy();
      expect(screen.queryByRole("heading", { level: 1, name: /\.pdf/ })).toBeNull();
      expect(reason).toBeTruthy();
      view.unmount();
    }
    expect(new Set(seen).size).toBe(1);
  });

  it("links back to the document list and offers nothing else", async () => {
    views[DOC] = "refused";
    mount();
    await refusalText();
    expect(screen.getByRole("link", { name: "문서 목록으로" }).getAttribute("href")).toBe(`/o/${ORG}/documents`);
    expect(screen.queryByTestId("pdf-highlight")).toBeNull();
    expect(openPdf).not.toHaveBeenCalled();
  });

  it("asks again every time it opens: access revoked between two opens gives the refusal at the second (cache refusal)", async () => {
    const first = mount();
    await screen.findByRole("heading", { level: 1, name: "구매 승인 절차.pdf" });
    first.unmount();

    views[DOC] = "refused";
    mount();

    await refusalText();
    expect(calls.filter((call) => call.url.includes("/view/"))).toHaveLength(2);
    expect(screen.queryByRole("heading", { name: "구매 승인 절차.pdf" })).toBeNull();
  });

  it("is the same state when the original is refused while reading (access revoked after opening)", async () => {
    openPdf.mockRejectedValue({ name: "ResponseException", status: 404 });
    mount();
    await refusalText();
    expect(screen.queryByText("구매 승인 절차.pdf")).toBeNull();
  });

  it("shows a retry for a server error, not the neutral state, and recovers", async () => {
    views[DOC] = "error";
    mount();

    expect(await screen.findByText("문서를 불러오지 못했습니다.")).toBeTruthy();
    expect(screen.queryByText("요청한 문서를 열 수 없습니다.")).toBeNull();
    views[DOC] = PDF_VIEW;
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByRole("heading", { level: 1, name: "구매 승인 절차.pdf" })).toBeTruthy();
  });
});
