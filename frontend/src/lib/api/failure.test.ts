import { describe, expect, it } from "vitest";
import { ApiError, NetworkError } from "./client";
import { retryHint } from "./failure";

describe("retryHint: the recovery line after a failed action", () => {
  it("asks to check the connection when the server could not be reached", () => {
    expect(retryHint(new NetworkError())).toBe("인터넷 연결을 확인한 뒤 다시 시도해 주세요.");
  });

  it("asks to slow down when the server rate-limited the request", () => {
    expect(retryHint(new ApiError(429, { code: "RATE_LIMITED" }))).toBe("요청이 너무 많습니다. 잠시 뒤 다시 시도해 주세요.");
  });

  it("falls back to a plain retry for anything else (5xx, proxy HTML, unexpected errors)", () => {
    expect(retryHint(new ApiError(502, {}))).toBe("잠시 뒤 다시 시도해 주세요.");
    expect(retryHint(new Error("boom"))).toBe("잠시 뒤 다시 시도해 주세요.");
  });
});
