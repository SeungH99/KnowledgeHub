import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "./client";
import { convertToConflictCopy, putDraft, readConflictCopy, saveDocument, startEditing, EDITOR_SCHEMA_VERSION } from "./editing";

type Call = { url: string; init: RequestInit };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const ORG = "11111111-1111-4111-8111-111111111111";
const DOC = "d0000000-0000-4000-8000-000000000001";
const DRAFT = "e0000000-0000-4000-8000-000000000001";
const TOKEN = "f0000000-0000-4000-8000-000000000001";
let calls: Call[];

beforeEach(() => {
  calls = [];
  resetCsrfToken();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      return url.endsWith("/auth/csrf/") ? json({ csrf_token: "t" }) : json({});
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const last = () => calls.at(-1)!;
const header = (call: Call, name: string) => new Headers(call.init.headers).get(name);
const base = `/api/v1/organizations/${ORG}/documents/${DOC}`;

describe("editing requests (API 명세서 3절 앱 안 문서 편집)", () => {
  it("starts editing with a POST, the key and no body", async () => {
    await startEditing(ORG, DOC, "k1");
    expect(last().url).toBe(`${base}/edit-lease/`);
    expect(last().init.method).toBe("POST");
    expect(last().init.body).toBeUndefined();
    expect(header(last(), "Idempotency-Key")).toBe("k1");
  });

  it("autosaves the exact content with the draft, base version, lease token and schema version", async () => {
    await putDraft(ORG, DOC, { draftId: DRAFT, baseVersionId: null, leaseToken: TOKEN, content: "a\r\nb\u{feff}" }, "k2");
    expect(last().url).toBe(`${base}/draft/`);
    expect(last().init.method).toBe("PUT");
    expect(JSON.parse(last().init.body as string)).toEqual({ draft_id: DRAFT, base_version_id: null, lease_token: TOKEN, schema_version: EDITOR_SCHEMA_VERSION, content: "a\r\nb\u{feff}" });
    expect(header(last(), "Idempotency-Key")).toBe("k2");
    expect(last().init.keepalive).toBeUndefined();
  });

  it("can ask the browser to finish an autosave while the page is going away (keepalive)", async () => {
    await putDraft(ORG, DOC, { draftId: DRAFT, baseVersionId: "v1", leaseToken: TOKEN, content: "x" }, "k3", { keepalive: true });
    expect(last().init.keepalive).toBe(true);
  });

  it("saves with the draft and lease only, and adds the scope only for a first save", async () => {
    await saveDocument(ORG, DOC, { draftId: DRAFT, leaseToken: TOKEN }, "k4");
    expect(last().url).toBe(`${base}/save/`);
    expect(JSON.parse(last().init.body as string)).toEqual({ draft_id: DRAFT, lease_token: TOKEN });

    await saveDocument(ORG, DOC, { draftId: DRAFT, leaseToken: TOKEN, scope: { visibility: "DEPARTMENTS", department_ids: ["d1"] } }, "k5");
    expect(JSON.parse(last().init.body as string)).toEqual({ draft_id: DRAFT, lease_token: TOKEN, scope: { visibility: "DEPARTMENTS", department_ids: ["d1"] } });
  });

  it("converts to a conflict copy, sending replace_existing only when the user chose to overwrite", async () => {
    await convertToConflictCopy(ORG, DOC, { draftId: DRAFT, replaceExisting: false }, "k6");
    expect(last().url).toBe(`${base}/draft/conflict-copy/`);
    expect(JSON.parse(last().init.body as string)).toEqual({ draft_id: DRAFT });

    await convertToConflictCopy(ORG, DOC, { draftId: DRAFT, replaceExisting: true }, "k7");
    expect(JSON.parse(last().init.body as string)).toEqual({ draft_id: DRAFT, replace_existing: true });
  });

  it("reads my conflict copy without letting the browser cache it", async () => {
    await readConflictCopy(ORG, DOC);
    expect(last().url).toBe(`${base}/conflict-copy/`);
    expect(last().init.cache).toBe("no-store");
  });
});
