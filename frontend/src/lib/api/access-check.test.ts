import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchAccessCheck, searchAccessDocuments, searchAccessUsers } from "./access-check";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const ORG = "11111111-1111-4111-8111-111111111111";
let urls: string[];

beforeEach(() => {
  urls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(url);
      return json({ count: 0, next: null, previous: null, results: [] });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("access check requests", () => {
  it("searches members and documents with the typed text", async () => {
    await searchAccessUsers(ORG, "영업");
    await searchAccessDocuments(ORG, "구매 승인");
    expect(urls[0]).toBe(`/api/v1/organizations/${ORG}/access-check/users/?q=${encodeURIComponent("영업")}`);
    expect(urls[1]).toBe(`/api/v1/organizations/${ORG}/access-check/documents/?q=${encodeURIComponent("구매 승인")}`);
  });

  it("leaves q out when nothing is typed", async () => {
    await searchAccessUsers(ORG, "");
    expect(urls[0]).toBe(`/api/v1/organizations/${ORG}/access-check/users/`);
  });

  it("asks for one verdict by user id and document id", async () => {
    await fetchAccessCheck(ORG, "7", "d1");
    expect(urls[0]).toBe(`/api/v1/organizations/${ORG}/access-check/?user_id=7&document_id=d1`);
  });
});
