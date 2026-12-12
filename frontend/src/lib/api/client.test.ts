import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, NetworkError, apiRequest, onUnauthorized, resetCsrfToken } from "./client";

type Call = { url: string; init: RequestInit };

function problem(status: number, code: string, extra: Record<string, unknown> = {}) {
  return new Response(
    JSON.stringify({
      type: `urn:knowledgehub:problem:${code.toLowerCase().replace(/_/g, "-")}`,
      title: "제목",
      status,
      detail: "상세",
      code,
      request_id: "req-1",
      recovery: "복구 안내",
      ...extra,
    }),
    { status, headers: { "Content-Type": "application/problem+json" } },
  );
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

let calls: Call[];
let responder: (call: Call) => Response | Promise<Response>;

beforeEach(() => {
  calls = [];
  resetCsrfToken();
  responder = () => json({});
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const call = { url, init };
      calls.push(call);
      return responder(call);
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

const header = (call: Call, name: string) => new Headers(call.init.headers).get(name);

describe("apiRequest", () => {
  it("sends GET to /api/v1 with the same-origin session cookie and no CSRF header", async () => {
    responder = () => json({ ok: true });

    const body = await apiRequest<{ ok: boolean }>("/auth/session/");

    expect(body).toEqual({ ok: true });
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe("/api/v1/auth/session/");
    expect(calls[0].init.credentials).toBe("same-origin");
    expect(header(calls[0], "Accept")).toBe("application/json");
    expect(header(calls[0], "X-CSRFToken")).toBeNull();
  });

  it("fetches a CSRF token before the first unsafe request and sends it with the JSON body", async () => {
    responder = (call) => (call.url.endsWith("/auth/csrf/") ? json({ csrf_token: "token-1" }) : json({ organizations: [] }));

    await apiRequest("/auth/login/", { method: "POST", body: { username: "u", password: "p" } });

    expect(calls.map((call) => call.url)).toEqual(["/api/v1/auth/csrf/", "/api/v1/auth/login/"]);
    expect(header(calls[1], "X-CSRFToken")).toBe("token-1");
    expect(header(calls[1], "Content-Type")).toBe("application/json");
    expect(calls[1].init.body).toBe(JSON.stringify({ username: "u", password: "p" }));
  });

  it("reuses the CSRF token for later unsafe requests", async () => {
    responder = (call) => (call.url.endsWith("/auth/csrf/") ? json({ csrf_token: "token-1" }) : new Response(null, { status: 204 }));

    await apiRequest("/auth/logout/", { method: "POST" });
    await apiRequest("/auth/logout/", { method: "POST" });

    expect(calls.filter((call) => call.url.endsWith("/auth/csrf/"))).toHaveLength(1);
  });

  it("fetches a fresh CSRF token after resetCsrfToken (the server rotates it on login and logout)", async () => {
    let issued = 0;
    responder = (call) => (call.url.endsWith("/auth/csrf/") ? json({ csrf_token: `token-${++issued}` }) : new Response(null, { status: 204 }));

    await apiRequest("/auth/logout/", { method: "POST" });
    resetCsrfToken();
    await apiRequest("/auth/logout/", { method: "POST" });

    expect(header(calls[calls.length - 1], "X-CSRFToken")).toBe("token-2");
  });

  it("returns undefined for a 204", async () => {
    responder = (call) => (call.url.endsWith("/auth/csrf/") ? json({ csrf_token: "t" }) : new Response(null, { status: 204 }));

    await expect(apiRequest("/auth/logout/", { method: "POST" })).resolves.toBeUndefined();
  });

  it("retries once with a new token when the server answers 403 CSRF_FAILED", async () => {
    let tokens = 0;
    responder = (call) => {
      if (call.url.endsWith("/auth/csrf/")) return json({ csrf_token: `token-${++tokens}` });
      return header(call, "X-CSRFToken") === "token-1" ? problem(403, "CSRF_FAILED") : json({ done: true });
    };

    const body = await apiRequest("/auth/login/", { method: "POST", body: {} });

    expect(body).toEqual({ done: true });
    expect(calls.map((call) => call.url)).toEqual([
      "/api/v1/auth/csrf/",
      "/api/v1/auth/login/",
      "/api/v1/auth/csrf/",
      "/api/v1/auth/login/",
    ]);
  });

  it("gives up after the one retry and throws the problem", async () => {
    responder = (call) => (call.url.endsWith("/auth/csrf/") ? json({ csrf_token: "t" }) : problem(403, "CSRF_FAILED"));

    await expect(apiRequest("/auth/login/", { method: "POST", body: {} })).rejects.toMatchObject({ code: "CSRF_FAILED" });
    expect(calls.filter((call) => call.url.endsWith("/auth/login/"))).toHaveLength(2);
  });

  it("throws ApiError with the problem+json fields", async () => {
    responder = () => problem(401, "AUTH_REQUIRED");

    const error = await apiRequest("/auth/session/").catch((caught) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 401,
      code: "AUTH_REQUIRED",
      requestId: "req-1",
      title: "제목",
      detail: "상세",
      recovery: "복구 안내",
    });
  });

  it("turns a non-JSON error body (proxy HTML 502, edge 413) into an ApiError without a code from the server", async () => {
    responder = () => new Response("<html>Bad Gateway</html>", { status: 502, headers: { "Content-Type": "text/html" } });

    const error = await apiRequest("/auth/session/").catch((caught) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 502, code: "UNKNOWN" });
  });

  it("throws NetworkError when fetch itself fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

    await expect(apiRequest("/auth/session/")).rejects.toBeInstanceOf(NetworkError);
  });

  it("does not leak the request body or token into the error message", async () => {
    responder = (call) => (call.url.endsWith("/auth/csrf/") ? json({ csrf_token: "secret-token" }) : problem(401, "AUTH_REQUIRED"));

    const error = (await apiRequest("/auth/login/", { method: "POST", body: { username: "kim", password: "hunter2" } }).catch(
      (caught) => caught,
    )) as Error;

    expect(JSON.stringify([error.message, error.name, String(error)])).not.toMatch(/hunter2|secret-token/);
  });
});

describe("onUnauthorized", () => {
  it("notifies listeners when a request gets 401 AUTH_REQUIRED", async () => {
    const listener = vi.fn();
    const off = onUnauthorized(listener);
    responder = () => problem(401, "AUTH_REQUIRED");

    await apiRequest("/organizations/o1/conversations/").catch(() => undefined);

    expect(listener).toHaveBeenCalledTimes(1);
    off();
  });

  it("stays quiet when the caller says the 401 is an expected answer (login failure)", async () => {
    const listener = vi.fn();
    const off = onUnauthorized(listener);
    responder = (call) => (call.url.endsWith("/auth/csrf/") ? json({ csrf_token: "t" }) : problem(401, "AUTH_REQUIRED"));

    await apiRequest("/auth/login/", { method: "POST", body: {}, expectUnauthorized: true }).catch(() => undefined);

    expect(listener).not.toHaveBeenCalled();
    off();
  });

  it("stops notifying after the unsubscribe function runs", async () => {
    const listener = vi.fn();
    onUnauthorized(listener)();
    responder = () => problem(401, "AUTH_REQUIRED");

    await apiRequest("/auth/session/").catch(() => undefined);

    expect(listener).not.toHaveBeenCalled();
  });
});

describe("apiRequest extra headers", () => {
  it("sends the Idempotency-Key header on a write and repeats it on the CSRF retry", async () => {
    let writes = 0;
    responder = (call) => {
      if (call.url.endsWith("/auth/csrf/")) return json({ csrf_token: `token-${calls.length}` });
      writes += 1;
      return writes === 1 ? problem(403, "CSRF_FAILED") : json({ id: "f" }, 201);
    };

    await apiRequest("/organizations/o/folders/", { method: "POST", body: { name: "a" }, headers: { "Idempotency-Key": "key-1" } });

    const writesSent = calls.filter((call) => call.url.endsWith("/folders/"));
    expect(writesSent.map((call) => header(call, "Idempotency-Key"))).toEqual(["key-1", "key-1"]);
  });
});
