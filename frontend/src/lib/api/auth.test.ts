import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "./client";
import {
  DEMO_ACCOUNTS,
  demoAccountOf,
  demoLogin,
  fetchConversations,
  fetchSession,
  login,
  logout,
  type Session,
} from "./auth";

type Call = { url: string; init: RequestInit };
let calls: Call[];
let responder: (call: Call) => Response;
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const session: Session = {
  user_id: "7",
  user: { display_name: "김서연" },
  organizations: [{ id: "11111111-1111-4111-8111-111111111111", name: "새봄유통", role: "ADMIN" }],
};

beforeEach(() => {
  calls = [];
  resetCsrfToken();
  responder = (call) => (call.url.endsWith("/auth/csrf/") ? json({ csrf_token: "t" }) : json(session));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      return responder({ url, init });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const bodies = () => calls.filter((call) => call.init.body).map((call) => JSON.parse(String(call.init.body)));

describe("auth endpoints", () => {
  it("fetchSession reads GET /auth/session/", async () => {
    await expect(fetchSession()).resolves.toEqual(session);
    expect(calls[0].url).toBe("/api/v1/auth/session/");
  });

  it("fetchSession answers null for a visitor without a session instead of throwing", async () => {
    responder = () =>
      new Response(JSON.stringify({ code: "AUTH_REQUIRED", status: 401 }), { status: 401, headers: { "Content-Type": "application/problem+json" } });

    await expect(fetchSession()).resolves.toBeNull();
  });

  it("login posts username and password, then forgets the CSRF token the server just rotated", async () => {
    await login("kim.buyer", "pw");
    await logout();

    expect(bodies()[0]).toEqual({ username: "kim.buyer", password: "pw" });
    // 로그인 뒤 두 번째 변경 요청(로그아웃)은 새 토큰을 다시 받는다.
    expect(calls.filter((call) => call.url.endsWith("/auth/csrf/"))).toHaveLength(2);
  });

  it("login treats a wrong password as an expected 401 (no session-expired notice)", async () => {
    responder = (call) =>
      call.url.endsWith("/auth/csrf/")
        ? json({ csrf_token: "t" })
        : new Response(JSON.stringify({ code: "AUTH_REQUIRED", status: 401 }), { status: 401, headers: { "Content-Type": "application/problem+json" } });
    const { onUnauthorized } = await import("./client");
    const listener = vi.fn();
    const off = onUnauthorized(listener);

    await expect(login("kim.buyer", "wrong")).rejects.toMatchObject({ code: "AUTH_REQUIRED" });

    expect(listener).not.toHaveBeenCalled();
    off();
  });

  it("demoLogin posts the account identifier", async () => {
    await demoLogin("demo-purchasing");

    expect(calls.some((call) => call.url === "/api/v1/auth/demo-login/")).toBe(true);
    expect(bodies()[0]).toEqual({ account: "demo-purchasing" });
  });

  it("logout posts an empty body and tolerates the 204", async () => {
    responder = (call) => (call.url.endsWith("/auth/csrf/") ? json({ csrf_token: "t" }) : new Response(null, { status: 204 }));

    await expect(logout()).resolves.toBeUndefined();
    expect(calls[calls.length - 1].url).toBe("/api/v1/auth/logout/");
  });

  it("fetchConversations reads the first cursor page for the organization", async () => {
    responder = () => json({ results: [{ id: "c1", title: "발주 전 승인", updated_at: "2026-12-12T01:00:00Z" }], next: null });

    const page = await fetchConversations("11111111-1111-4111-8111-111111111111");

    expect(calls[0].url).toBe("/api/v1/organizations/11111111-1111-4111-8111-111111111111/conversations/");
    expect(page.results[0].title).toBe("발주 전 승인");
  });
});

describe("demo accounts (fictional, backend seed_demo)", () => {
  it("lists exactly three accounts with a one-line description of what they can see (DR14, DR28)", () => {
    expect(DEMO_ACCOUNTS.map((account) => account.account)).toEqual(["demo-purchasing", "demo-sales", "demo-hanbit"]);
    expect(DEMO_ACCOUNTS.map((account) => account.label)).toEqual(["새봄유통 구매팀", "새봄유통 영업팀", "한빛유통"]);
    expect(DEMO_ACCOUNTS.map((account) => account.visible)).toEqual([
      "새봄유통 공통 규정과 구매팀 규정을 볼 수 있습니다.",
      "새봄유통 공통 규정을 볼 수 있습니다.",
      "한빛유통 공통 규정을 볼 수 있습니다.",
    ]);
  });

  it("recognises the signed-in demo account from the session's display name", () => {
    expect(
      demoAccountOf({ ...session, user: { display_name: "체험 영업팀" }, organizations: [{ ...session.organizations[0], role: "DEMO" }] })?.account,
    ).toBe("demo-sales");
    expect(demoAccountOf(session)).toBeNull();
  });

  it("does not treat a regular user as a demo account just because the display name matches", () => {
    const lookalike: Session = {
      user_id: "9",
      user: { display_name: "체험 구매팀" },
      organizations: [{ id: "11111111-1111-4111-8111-111111111111", name: "새봄유통", role: "MEMBER" }],
    };

    expect(demoAccountOf(lookalike)).toBeNull();
  });

  it("recognises a demo account only when the session holds a DEMO membership", () => {
    const demo: Session = {
      user_id: "9",
      user: { display_name: "체험 구매팀" },
      organizations: [{ id: "11111111-1111-4111-8111-111111111111", name: "새봄유통", role: "DEMO" }],
    };

    expect(demoAccountOf(demo)?.account).toBe("demo-purchasing");
  });
});
