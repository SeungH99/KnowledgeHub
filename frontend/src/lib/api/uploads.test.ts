import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "./client";
import { installFakeXhr, type XhrCall } from "./fake-xhr";
import { cancelUploadBatch, createUploadBatch, fetchUploadBatch, sendDocumentFile } from "./uploads";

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
      return url.endsWith("/auth/csrf/") ? json({ csrf_token: "t" }) : json({ id: "b1" }, 201);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const header = (call: Call, name: string) => new Headers(call.init.headers).get(name);

describe("upload batch requests", () => {
  it("creates a batch with the target folder, the scope and the relative path and size of every file, under one idempotency key", async () => {
    await createUploadBatch(
      ORG,
      { targetFolderId: "f1", scope: { visibility: "DEPARTMENTS", department_ids: ["d1"] }, items: [{ relative_path: "구매/a.pdf", size: 10 }] },
      "key-1",
    );

    const call = calls.find((item) => item.url.includes("upload-batches"))!;
    expect(call.url).toBe(`/api/v1/organizations/${ORG}/upload-batches/`);
    expect(call.init.method).toBe("POST");
    expect(header(call, "Idempotency-Key")).toBe("key-1");
    expect(JSON.parse(call.init.body as string)).toEqual({
      target_folder_id: "f1",
      scope: { visibility: "DEPARTMENTS", department_ids: ["d1"] },
      items: [{ relative_path: "구매/a.pdf", size: 10 }],
    });
  });

  it("reads one batch summary", async () => {
    await fetchUploadBatch(ORG, "b1");
    expect(calls.at(-1)?.url).toBe(`/api/v1/organizations/${ORG}/upload-batches/b1/`);
  });

  it("cancels a batch with an idempotency key and no body", async () => {
    await cancelUploadBatch(ORG, "b1", "key-2");
    const call = calls.at(-1)!;
    expect(call.url).toBe(`/api/v1/organizations/${ORG}/upload-batches/b1/cancel/`);
    expect(call.init.method).toBe("POST");
    expect(header(call, "Idempotency-Key")).toBe("key-2");
    expect(call.init.body).toBeUndefined();
  });
});

describe("sendDocumentFile", () => {
  it("posts the file part to the document's file route with its own key and reports progress", async () => {
    const seen: XhrCall[] = [];
    installFakeXhr((call, control) => {
      seen.push(call);
      control.progress(5, 10);
      return json({ id: "d1" }, 202);
    });
    const progress: number[] = [];

    await sendDocumentFile(ORG, "d1", new File(["abc"], "a.pdf"), "key-3", { onProgress: (fraction) => progress.push(fraction) });

    expect(seen[0].url).toBe(`/api/v1/organizations/${ORG}/documents/d1/file/`);
    expect(seen[0].headers.get("Idempotency-Key")).toBe("key-3");
    expect((seen[0].body as FormData).get("file")).toBeInstanceOf(File);
    expect(progress).toEqual([0.5]);
  });
});
