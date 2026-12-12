import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, resetCsrfToken } from "./client";
import { fetchChunk, fetchDocumentView, fetchViewContent, isRefusal } from "./viewer";

const ORG = "11111111-1111-4111-8111-111111111111";
const DOC = "22222222-2222-4222-8222-222222222222";
type Call = { url: string; init: RequestInit };
let calls: Call[];
let responder: (call: Call) => Response;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": status >= 400 ? "application/problem+json" : "application/json" } });

beforeEach(() => {
  calls = [];
  resetCsrfToken();
  responder = () => json({});
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      return responder({ url, init });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("열람 API 읽기 (API 명세서 5절)", () => {
  it("reads a chunk by id and never lets the browser reuse an earlier answer", async () => {
    const body = { chunk_id: "k1", document: { id: DOC, title: "구매 규정", format: "pdf" }, version: { id: "v1", version_no: 2 }, locator: { kind: "page", page: 2, para: 1 }, location_label: "2쪽", blocks: [], file_url: "/f" };
    responder = () => json(body);

    await expect(fetchChunk(ORG, "k1")).resolves.toEqual(body);
    expect(calls[0].url).toBe(`/api/v1/organizations/${ORG}/chunks/k1/`);
    expect(calls[0].init.cache).toBe("no-store");
  });

  it("asks the view endpoint for the cited version only when one is given", async () => {
    responder = () => json({ document: { id: DOC, title: "x", format: "pdf" }, version: { id: "v3", version_no: 3 }, viewer: "pdfjs", content_url: "/c", notice: null });

    await fetchDocumentView(ORG, DOC);
    await fetchDocumentView(ORG, DOC, "33333333-3333-4333-8333-333333333333");

    expect(calls[0].url).toBe(`/api/v1/organizations/${ORG}/documents/${DOC}/view/`);
    expect(calls[1].url).toBe(`/api/v1/organizations/${ORG}/documents/${DOC}/view/?version_id=33333333-3333-4333-8333-333333333333`);
    expect(calls.every((call) => call.init.cache === "no-store")).toBe(true);
  });

  it("reads the sanitised HTML as text from the content url the API gave", async () => {
    responder = () => new Response("<h1 data-loc='{}'>제목</h1>", { status: 200, headers: { "Content-Type": "text/html; charset=utf-8" } });

    await expect(fetchViewContent(`/api/v1/organizations/${ORG}/documents/${DOC}/view/content/`)).resolves.toBe("<h1 data-loc='{}'>제목</h1>");
    expect(calls[0].url).toBe(`/api/v1/organizations/${ORG}/documents/${DOC}/view/content/`);
    expect(calls[0].init.cache).toBe("no-store");
    // DRF는 JSON 렌더러만 갖고 있어 Accept: text/html이면 406이다(실제 스택에서 확인). 어떤 유형이든 받는다고 알린다.
    expect(new Headers(calls[0].init.headers).get("Accept")).toBe("*/*");
  });

  it("raises a refusal as ApiError and recognises only 404 as the same refusal for every reason", async () => {
    responder = () => json({ code: "NOT_FOUND", status: 404 }, 404);
    const error = await fetchChunk(ORG, "k1").catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(ApiError);
    expect(isRefusal(error)).toBe(true);

    responder = () => json({ code: "SERVER_ERROR" }, 500);
    expect(isRefusal(await fetchChunk(ORG, "k1").catch((reason: unknown) => reason))).toBe(false);
    expect(isRefusal(new Error("x"))).toBe(false);
  });

  it("rejects a content url that points outside this API so the sanitised page is never read from somewhere else", async () => {
    await expect(fetchViewContent("https://evil.example/x")).rejects.toThrow();
    expect(calls).toHaveLength(0);
  });
});
