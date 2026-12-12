import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, NetworkError, apiUpload, onUnauthorized, resetCsrfToken } from "./client";
import { FakeXhr, installFakeXhr, type XhrCall } from "./fake-xhr";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const problem = (status: number, code: string) =>
  new Response(JSON.stringify({ status, code, title: code, detail: "", request_id: "req-1", recovery: "" }), {
    status,
    headers: { "Content-Type": "application/problem+json" },
  });

let csrfCalls: number;
let xhrCalls: XhrCall[];

beforeEach(() => {
  resetCsrfToken();
  csrfCalls = 0;
  xhrCalls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => {
      csrfCalls += 1;
      return json({ csrf_token: `token-${csrfCalls}` });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

function form(name = "a.pdf") {
  const body = new FormData();
  body.append("file", new File(["%PDF-1.4"], name, { type: "application/pdf" }));
  return body;
}

describe("apiUpload", () => {
  it("posts the multipart body to /api/v1 with the CSRF token and the extra headers, and returns the JSON answer", async () => {
    installFakeXhr((call) => {
      xhrCalls.push(call);
      return json({ id: "d1" }, 202);
    });

    const result = await apiUpload<{ id: string }>("/organizations/o/documents/d1/file/", { body: form(), headers: { "Idempotency-Key": "key-1" } });

    expect(result).toEqual({ id: "d1" });
    expect(xhrCalls).toHaveLength(1);
    expect(xhrCalls[0].method).toBe("POST");
    expect(xhrCalls[0].url).toBe("/api/v1/organizations/o/documents/d1/file/");
    expect(xhrCalls[0].headers.get("X-CSRFToken")).toBe("token-1");
    expect(xhrCalls[0].headers.get("Idempotency-Key")).toBe("key-1");
    expect(xhrCalls[0].headers.get("Content-Type")).toBeNull();
    expect(xhrCalls[0].body).toBeInstanceOf(FormData);
  });

  it("reports the sent fraction while the file goes out", async () => {
    installFakeXhr(async (_call, control) => {
      control.progress(25, 100);
      control.progress(100, 100);
      return json({}, 202);
    });
    const seen: number[] = [];

    await apiUpload("/x/", { body: form(), onProgress: (fraction) => seen.push(fraction) });

    expect(seen).toEqual([0.25, 1]);
  });

  it("turns a problem+json answer into an ApiError with the status and code", async () => {
    installFakeXhr(() => problem(422, "FORMAT_MISMATCH"));

    const error = await apiUpload("/x/", { body: form() }).catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 422, code: "FORMAT_MISMATCH" });
  });

  it("turns a connection failure into a NetworkError", async () => {
    installFakeXhr(() => "network");

    await expect(apiUpload("/x/", { body: form() })).rejects.toBeInstanceOf(NetworkError);
  });

  it("sends again once with a fresh CSRF token and the same headers when the token was stale", async () => {
    let attempt = 0;
    installFakeXhr((call) => {
      xhrCalls.push(call);
      attempt += 1;
      return attempt === 1 ? problem(403, "CSRF_FAILED") : json({}, 202);
    });

    await apiUpload("/x/", { body: form(), headers: { "Idempotency-Key": "key-1" } });

    expect(xhrCalls.map((call) => call.headers.get("X-CSRFToken"))).toEqual(["token-1", "token-2"]);
    expect(xhrCalls.map((call) => call.headers.get("Idempotency-Key"))).toEqual(["key-1", "key-1"]);
  });

  it("tells the session-expired listeners when a signed-in upload gets 401", async () => {
    installFakeXhr(() => problem(401, "AUTH_REQUIRED"));
    const listener = vi.fn();
    const off = onUnauthorized(listener);

    await expect(apiUpload("/x/", { body: form() })).rejects.toBeInstanceOf(ApiError);
    off();

    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("aborts the request and rejects with an AbortError when the signal fires", async () => {
    installFakeXhr(() => new Promise(() => undefined));
    const controller = new AbortController();

    const pending = apiUpload("/x/", { body: form(), signal: controller.signal });
    await vi.waitFor(() => expect(FakeXhr.instances).toHaveLength(1));
    controller.abort();

    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(FakeXhr.instances[0].aborted).toBe(true);
  });
});
