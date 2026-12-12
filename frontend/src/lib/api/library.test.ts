import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "./client";
import { createDocument, createFolder, deleteFolder, fetchDocuments, fetchFolders, fetchFormats, moveFolder, renameFolder } from "./library";

type Call = { url: string; init: RequestInit };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const ORG = "11111111-1111-4111-8111-111111111111";
const FOLDER = "22222222-2222-4222-8222-222222222222";
let calls: Call[];
let responder: (call: Call) => Response;

beforeEach(() => {
  calls = [];
  resetCsrfToken();
  responder = () => json({});
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const call = { url, init };
      calls.push(call);
      return url.endsWith("/auth/csrf/") ? json({ csrf_token: "t" }) : responder(call);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const lastCall = () => calls[calls.length - 1];
const header = (call: Call, name: string) => new Headers(call.init.headers).get(name);

describe("reads", () => {
  it("asks for the root folder when there is no parent and for the direct children otherwise, following every page", async () => {
    responder = (call) =>
      call.url.includes("page=2")
        ? json({ count: 2, next: null, previous: 1, results: [{ id: "b", parent_id: null, name: "나", has_children: false }] })
        : json({ count: 2, next: 2, previous: null, results: [{ id: "a", parent_id: null, name: "가", has_children: true }] });

    const root = await fetchFolders(ORG, null);
    expect(root.map((folder) => folder.id)).toEqual(["a", "b"]);
    expect(calls[0].url).toBe(`/api/v1/organizations/${ORG}/folders/?page_size=100`);
    expect(calls[1].url).toBe(`/api/v1/organizations/${ORG}/folders/?page_size=100&page=2`);

    calls.length = 0;
    responder = () => json({ count: 0, next: null, previous: null, results: [] });
    await fetchFolders(ORG, FOLDER);
    expect(calls[0].url).toBe(`/api/v1/organizations/${ORG}/folders/?page_size=100&parent_id=${FOLDER}`);
  });

  it("lists the documents of one folder", async () => {
    responder = () => json({ count: 1, next: null, previous: null, results: [{ id: "d", title: "가.md", format: "md", folder_id: FOLDER, updated_at: "2026-12-01T00:00:00Z" }] });
    const documents = await fetchDocuments(ORG, FOLDER);
    expect(documents).toHaveLength(1);
    expect(calls[0].url).toBe(`/api/v1/organizations/${ORG}/documents/?page_size=100&folder_id=${FOLDER}`);
  });

  it("reads the format table", async () => {
    responder = () => json({ count: 1, next: null, previous: null, results: [{ format: "md", label: "마크다운", extensions: [".md"], edit_grade: "SOURCE_TEXT", icon_key: "file-pen-line" }] });
    expect((await fetchFormats(ORG))[0].extensions).toEqual([".md"]);
    expect(lastCall().url).toBe(`/api/v1/organizations/${ORG}/formats/?page_size=100`);
  });
});

describe("writes carry the Idempotency-Key and the documented body", () => {
  it("creates a folder", async () => {
    responder = () => json({ id: "n", parent_id: FOLDER, name: "새", has_children: false }, 201);
    await createFolder(ORG, FOLDER, "새", "key-1");
    expect(lastCall().url).toBe(`/api/v1/organizations/${ORG}/folders/`);
    expect(lastCall().init.method).toBe("POST");
    expect(JSON.parse(lastCall().init.body as string)).toEqual({ parent_id: FOLDER, name: "새" });
    expect(header(lastCall(), "Idempotency-Key")).toBe("key-1");
  });

  it("renames, moves and deletes a folder", async () => {
    await renameFolder(ORG, FOLDER, "이름", "k2");
    expect(lastCall().init.method).toBe("PATCH");
    expect(lastCall().url).toBe(`/api/v1/organizations/${ORG}/folders/${FOLDER}/`);
    expect(JSON.parse(lastCall().init.body as string)).toEqual({ name: "이름" });
    expect(header(lastCall(), "Idempotency-Key")).toBe("k2");

    await moveFolder(ORG, FOLDER, "parent", "k3");
    expect(lastCall().url).toBe(`/api/v1/organizations/${ORG}/folders/${FOLDER}/move/`);
    expect(JSON.parse(lastCall().init.body as string)).toEqual({ new_parent_id: "parent" });
    expect(header(lastCall(), "Idempotency-Key")).toBe("k3");

    await deleteFolder(ORG, FOLDER, "k4");
    expect(lastCall().init.method).toBe("DELETE");
    expect(lastCall().url).toBe(`/api/v1/organizations/${ORG}/folders/${FOLDER}/`);
    expect(header(lastCall(), "Idempotency-Key")).toBe("k4");
  });

  it("creates a document in a folder with its title and format", async () => {
    await createDocument(ORG, FOLDER, "새 문서.md", "md", "k5");
    expect(lastCall().url).toBe(`/api/v1/organizations/${ORG}/folders/${FOLDER}/documents/`);
    expect(JSON.parse(lastCall().init.body as string)).toEqual({ title: "새 문서.md", format: "md" });
    expect(header(lastCall(), "Idempotency-Key")).toBe("k5");
  });
});
