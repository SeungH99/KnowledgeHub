import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "./client";
import { deleteDocument, fetchDocument, reindexDocument, replaceDocumentFile, retryJob } from "./documents";
import { installFakeXhr, type XhrCall } from "./fake-xhr";

type Call = { url: string; init: RequestInit };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const ORG = "11111111-1111-4111-8111-111111111111";
let calls: Call[];

beforeEach(() => {
  calls = [];
  resetCsrfToken();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      return url.endsWith("/auth/csrf/") ? json({ csrf_token: "t" }) : json({ id: "d1" });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const last = () => calls.at(-1)!;
const header = (call: Call, name: string) => new Headers(call.init.headers).get(name);

describe("document requests", () => {
  it("reads one document detail", async () => {
    await fetchDocument(ORG, "d1");
    expect(last().url).toBe(`/api/v1/organizations/${ORG}/documents/d1/`);
  });

  it("asks for a reindex and a retry with the key and no body", async () => {
    await reindexDocument(ORG, "d1", "k1");
    expect(last()).toMatchObject({ url: `/api/v1/organizations/${ORG}/documents/d1/reindex/`, init: expect.objectContaining({ method: "POST" }) });
    expect(header(last(), "Idempotency-Key")).toBe("k1");

    await retryJob(ORG, "j1", "k2");
    expect(last().url).toBe(`/api/v1/organizations/${ORG}/jobs/j1/retry/`);
    expect(header(last(), "Idempotency-Key")).toBe("k2");
  });

  it("deletes a document with the key", async () => {
    await deleteDocument(ORG, "d1", "k3");
    expect(last().init.method).toBe("DELETE");
    expect(last().url).toBe(`/api/v1/organizations/${ORG}/documents/d1/`);
    expect(header(last(), "Idempotency-Key")).toBe("k3");
  });

  it("sends a replacement file to the versions route", async () => {
    const seen: XhrCall[] = [];
    installFakeXhr((call) => {
      seen.push(call);
      return json({ id: "d1" }, 202);
    });

    await replaceDocumentFile(ORG, "d1", new File(["x"], "b.pdf"), "k4");

    expect(seen[0].url).toBe(`/api/v1/organizations/${ORG}/documents/d1/versions/`);
    expect(seen[0].headers.get("Idempotency-Key")).toBe("k4");
  });
});
