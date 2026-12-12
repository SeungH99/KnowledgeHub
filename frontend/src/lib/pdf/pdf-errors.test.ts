import { describe, expect, it } from "vitest";
import { isPdfRefusal } from "./pdf-errors";

describe("isPdfRefusal (원문 범위 요청이 거절됐는가)", () => {
  it("is true only for 404, the one refusal the API sends for every reason (revoked, deleted, replaced)", () => {
    expect(isPdfRefusal({ name: "ResponseException", status: 404 })).toBe(true);
  });

  it("is false for 401 (session expired: retry after login) and 403 (the read API never sends it)", () => {
    expect(isPdfRefusal({ name: "ResponseException", status: 401 })).toBe(false);
    expect(isPdfRefusal({ name: "ResponseException", status: 403 })).toBe(false);
  });

  it("is false for a damaged file, a network error, a cancelled render and a server error", () => {
    expect(isPdfRefusal({ name: "InvalidPDFException" })).toBe(false);
    expect(isPdfRefusal({ name: "ResponseException", status: 500 })).toBe(false);
    expect(isPdfRefusal({ name: "ResponseException", status: 0 })).toBe(false);
    expect(isPdfRefusal(new Error("Failed to fetch"))).toBe(false);
    expect(isPdfRefusal(null)).toBe(false);
    expect(isPdfRefusal("404")).toBe(false);
  });

  it("looks through a wrapped cause", () => {
    expect(isPdfRefusal({ name: "Error", cause: { status: 404 } })).toBe(true);
  });
});
