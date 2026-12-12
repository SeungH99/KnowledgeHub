import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, NetworkError, apiStream, onUnauthorized, resetCsrfToken } from "./client";

const problem = (status: number, body: Record<string, unknown>) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/problem+json" } });
const stream = () => new Response("event: turn\ndata: {}\n\n", { status: 200, headers: { "Content-Type": "text/event-stream" } });

let calls: Array<{ url: string; init: RequestInit }>;
let respond: (url: string, init: RequestInit) => Response | Promise<Response>;

beforeEach(() => {
  resetCsrfToken();
  calls = [];
  respond = (url) => (url.endsWith("/auth/csrf/") ? new Response(JSON.stringify({ csrf_token: "tok" }), { status: 200 }) : stream());
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      return respond(url, init);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("apiStream (fetch POST로 SSE 응답을 받는다)", () => {
  it("POSTs JSON with the CSRF token and asks for text/event-stream, then hands back the response", async () => {
    const response = await apiStream("/organizations/o1/queries/", { body: { question: "질문" } });

    const sent = calls.find((call) => call.url.endsWith("/queries/"))!;
    const headers = sent.init.headers as Record<string, string>;
    expect(sent.init.method).toBe("POST");
    expect(sent.init.credentials).toBe("same-origin");
    expect(headers["X-CSRFToken"]).toBe("tok");
    expect(headers.Accept).toBe("text/event-stream");
    expect(headers["Content-Type"]).toBe("application/json");
    expect(sent.init.body).toBe(JSON.stringify({ question: "질문" }));
    expect(response.headers.get("Content-Type")).toBe("text/event-stream");
  });

  it("turns a problem+json refusal before the stream into an ApiError that keeps the reason", async () => {
    respond = (url) =>
      url.endsWith("/auth/csrf/") ? new Response(JSON.stringify({ csrf_token: "tok" })) : problem(429, { code: "RATE_LIMITED", reason: "GENERATION_IN_PROGRESS", request_id: "r1" });

    const error = await apiStream("/organizations/o1/queries/", { body: {} }).catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(429);
    expect((error as ApiError).problem.reason).toBe("GENERATION_IN_PROGRESS");
  });

  it("retries once with a fresh token when the CSRF token is stale", async () => {
    let queryCalls = 0;
    let tokens = 0;
    respond = (url) => {
      if (url.endsWith("/auth/csrf/")) return new Response(JSON.stringify({ csrf_token: `tok${(tokens += 1)}` }));
      queryCalls += 1;
      return queryCalls === 1 ? problem(403, { code: "CSRF_FAILED" }) : stream();
    };

    const response = await apiStream("/organizations/o1/queries/", { body: {} });

    expect(response.status).toBe(200);
    const sentTokens = calls.filter((call) => call.url.endsWith("/queries/")).map((call) => (call.init.headers as Record<string, string>)["X-CSRFToken"]);
    expect(sentTokens).toEqual(["tok1", "tok2"]);
  });

  it("announces a 401 (session expired) unless the caller expects it", async () => {
    respond = (url) => (url.endsWith("/auth/csrf/") ? new Response(JSON.stringify({ csrf_token: "tok" })) : problem(401, { code: "AUTH_REQUIRED" }));
    const heard = vi.fn();
    const off = onUnauthorized(heard);

    await apiStream("/organizations/o1/queries/", { body: {} }).catch(() => undefined);
    expect(heard).toHaveBeenCalledTimes(1);

    await apiStream("/organizations/o1/queries/", { body: {}, expectUnauthorized: true }).catch(() => undefined);
    expect(heard).toHaveBeenCalledTimes(1);
    off();
  });

  it("raises NetworkError when the request never reaches the server", async () => {
    respond = (url) => {
      if (url.endsWith("/auth/csrf/")) return new Response(JSON.stringify({ csrf_token: "tok" }));
      throw new TypeError("failed to fetch");
    };

    await expect(apiStream("/organizations/o1/queries/", { body: {} })).rejects.toBeInstanceOf(NetworkError);
  });

  it("passes the abort signal to fetch", async () => {
    const controller = new AbortController();
    await apiStream("/organizations/o1/queries/", { body: {}, signal: controller.signal });

    expect(calls.find((call) => call.url.endsWith("/queries/"))!.init.signal).toBe(controller.signal);
  });
});
