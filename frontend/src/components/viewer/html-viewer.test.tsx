import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import type { DocumentView } from "@/lib/api/viewer";
import { anchorOf, type Locator } from "@/lib/locator";
import { json, refused } from "@/components/source/source-test-support";
import { HtmlViewer } from "./html-viewer";

const ORG = "11111111-1111-4111-8111-111111111111";
const DOC = "d0000000-0000-4000-8000-000000000002";
const attr = (locator: object) => anchorOf(locator).replace(/"/g, "&quot;");
const HEADING: Locator = { kind: "heading", path: ["3. 거래처 등록"], para: 1 };
const BODY: Locator = { kind: "heading", path: ["3. 거래처 등록"], para: 2 };
const STORED = `<h1 data-loc="${attr(HEADING)}">3. 거래처 등록</h1><p data-loc="${attr(BODY)}">신규 거래처는 서류를 낸다.</p>`;
const VIEW: DocumentView = {
  document: { id: DOC, title: "거래처 관리 매뉴얼", format: "md" },
  version: { id: "e0000000-0000-4000-8000-000000000002", version_no: 3 },
  viewer: "html",
  content_url: `/api/v1/organizations/${ORG}/documents/${DOC}/view/content/`,
  notice: null,
};

let respond: () => Response | Promise<Response>;
let calls: Array<{ url: string; init: RequestInit }>;
beforeEach(() => {
  resetCsrfToken();
  calls = [];
  respond = () => new Response(STORED, { status: 200, headers: { "Content-Type": "text/html; charset=utf-8" } });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      return respond();
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const props = { orgId: ORG, view: VIEW, locators: [] as Locator[], onRefused: vi.fn(), onPositioned: vi.fn() };
const frame = () => screen.findByTitle("거래처 관리 매뉴얼") as Promise<HTMLIFrameElement>;
/** jsdom은 srcdoc을 읽어 들이지 않는다. 브라우저가 하는 일(srcdoc 문서를 iframe에 쓰고 load를 알린다)을 대신한다. jsdom은 문서를 닫을 때 load를 스스로 알린다. */
async function load(iframe: HTMLIFrameElement) {
  // iframe 안 요소는 iframe 창의 Element이고 jsdom에는 scrollIntoView가 없다.
  const scroll = vi.fn();
  (iframe.contentWindow as unknown as { Element: { prototype: { scrollIntoView: unknown } } }).Element.prototype.scrollIntoView = scroll;
  props.onPositioned.mockClear();
  const doc = iframe.contentDocument!;
  doc.open();
  doc.write(iframe.getAttribute("srcdoc") ?? "");
  doc.close();
  await waitFor(() => expect(props.onPositioned).toHaveBeenCalled());
  return scroll;
}

describe("html 뷰어: 격리 iframe (시스템 아키텍처 3.5절)", () => {
  it("puts the sanitised HTML into a sandboxed iframe without scripts, titled with the document name", async () => {
    render(<HtmlViewer {...props} locators={[]} />);

    const iframe = await frame();
    expect(iframe.getAttribute("sandbox")).toBe("allow-same-origin");
    expect(iframe.getAttribute("sandbox")).not.toContain("allow-scripts");
    expect(iframe.getAttribute("srcdoc")).toContain("신규 거래처는 서류를 낸다.");
    expect(calls[0].url).toBe(VIEW.content_url);
    expect(calls[0].init.cache).toBe("no-store");
  });

  it("shows a skeleton while the content is read", async () => {
    let release!: () => void;
    respond = () => new Promise<Response>((resolve) => { release = () => resolve(new Response(STORED, { status: 200 })); });
    render(<HtmlViewer {...props} />);

    expect(screen.getByLabelText("문서를 불러오는 중")).toBeTruthy();
    release();
    await frame();
    expect(screen.queryByLabelText("문서를 불러오는 중")).toBeNull();
  });

  it("highlights the cited elements through the iframe document, scrolls to the first and reports the move", async () => {
    render(<HtmlViewer {...props} locators={[HEADING, BODY]} />);
    const iframe = await frame();

    const scroll = await load(iframe);

    const doc = iframe.contentDocument!;
    expect(Array.from(doc.querySelectorAll("[data-cited]")).map((node) => node.textContent)).toEqual(["3. 거래처 등록", "신규 거래처는 서류를 낸다."]);
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(scroll.mock.contexts[0]).toBe(doc.querySelector("[data-cited]"));
  });

  it("highlights nothing when no location is cited (changed-version notice, D67) and does not scroll", async () => {
    props.onPositioned.mockClear();
    render(<HtmlViewer {...props} locators={[]} />);
    const iframe = await frame();

    const scroll = await load(iframe);

    expect(iframe.contentDocument!.querySelectorAll("[data-cited]")).toHaveLength(0);
    expect(scroll).not.toHaveBeenCalled();
  });

  it("is the same refusal for a 404 and a retry alert for a server error", async () => {
    props.onRefused.mockClear();
    respond = () => refused();
    const { unmount } = render(<HtmlViewer {...props} />);
    await waitFor(() => expect(props.onRefused).toHaveBeenCalledTimes(1));
    expect(screen.queryByTitle("거래처 관리 매뉴얼")).toBeNull();
    unmount();

    respond = () => json({ code: "SERVER_ERROR" }, 500);
    render(<HtmlViewer {...props} />);
    expect(await screen.findByText("문서를 불러오지 못했습니다.")).toBeTruthy();
    respond = () => new Response(STORED, { status: 200 });
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    await frame();
    expect(props.onRefused).toHaveBeenCalledTimes(1);
  });
});
