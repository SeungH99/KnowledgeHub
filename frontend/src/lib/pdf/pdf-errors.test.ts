import { describe, expect, it } from "vitest";
import { isPdfRefusal } from "./pdf-errors";

describe("isPdfRefusal (원문 범위 요청이 거절됐는가)", () => {
  it("is true for a response error whose status is a refusal: 404 (same refusal for every reason), 401, 403", () => {
    expect(isPdfRefusal({ name: "ResponseException", status: 404 })).toBe(true);
    expect(isPdfRefusal({ name: "ResponseException", status: 403 })).toBe(true);
    expect(isPdfRefusal({ name: "ResponseException", status: 401 })).toBe(true);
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
