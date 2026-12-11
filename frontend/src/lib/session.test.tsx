import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Session } from "./api/auth";
import { resetCsrfToken } from "./api/client";
import { SessionProvider, useSession } from "./session";

const A = "11111111-1111-4111-8111-111111111111";
const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [{ id: A, name: "새봄유통", role: "ADMIN" }] };
const json = (body: unknown, status = 200, type = "application/json") =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });
const unauthorized = () => json({ code: "AUTH_REQUIRED", status: 401 }, 401, "application/problem+json");

let responder: (url: string, init: RequestInit) => Response | Promise<Response>;
const calls: string[] = [];

beforeEach(() => {
  calls.length = 0;
  resetCsrfToken();
  responder = () => json(session);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push(`${init.method ?? "GET"} ${url}`);
      if (url.endsWith("/auth/csrf/")) return json({ csrf_token: "t" });
      return responder(url, init);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

function Probe() {
  const state = useSession();
  return (
    <div>
      <p data-testid="status">{state.status}</p>
      <p data-testid="expired">{String(state.status === "anonymous" && state.expired)}</p>
      <p data-testid="name">{state.status === "authenticated" ? state.session.user.display_name : ""}</p>
      <button onClick={() => state.signIn({ ...session, user: { display_name: "이하준" } })}>signIn</button>
      <button onClick={() => void state.signOut()}>signOut</button>
      <button onClick={() => void state.refresh()}>refresh</button>
      <button onClick={() => void state.retry()}>retry</button>
    </div>
  );
}
const status = () => screen.getByTestId("status").textContent;

describe("SessionProvider", () => {
  it("starts loading, then becomes authenticated with the server session", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);

    expect(status()).toBe("loading");
    await waitFor(() => expect(status()).toBe("authenticated"));
    expect(screen.getByTestId("name").textContent).toBe("김서연");
  });

  it("is anonymous (not expired) for a first-time visitor", async () => {
    responder = unauthorized;
    render(<SessionProvider><Probe /></SessionProvider>);

    await waitFor(() => expect(status()).toBe("anonymous"));
    expect(screen.getByTestId("expired").textContent).toBe("false");
  });

  it("reports a failed lookup as an error and can retry", async () => {
    responder = () => { throw new TypeError("Failed to fetch"); };
    render(<SessionProvider><Probe /></SessionProvider>);
    await waitFor(() => expect(status()).toBe("error"));

    responder = () => json(session);
    await userEvent.click(screen.getByRole("button", { name: "retry" }));

    await waitFor(() => expect(status()).toBe("authenticated"));
  });

  it("turns anonymous and expired when a later request gets 401 after a session existed", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    await waitFor(() => expect(status()).toBe("authenticated"));

    responder = unauthorized;
    const { apiRequest } = await import("./api/client");
    await act(async () => { await apiRequest("/organizations/x/conversations/").catch(() => undefined); });

    expect(status()).toBe("anonymous");
    expect(screen.getByTestId("expired").textContent).toBe("true");
  });

  it("signIn adopts a session the login call already returned, without another request", async () => {
    responder = unauthorized;
    render(<SessionProvider><Probe /></SessionProvider>);
    await waitFor(() => expect(status()).toBe("anonymous"));
    const before = calls.length;

    await userEvent.click(screen.getByRole("button", { name: "signIn" }));

    expect(status()).toBe("authenticated");
    expect(screen.getByTestId("name").textContent).toBe("이하준");
    expect(calls.length).toBe(before);
  });

  it("signOut ends the server session and goes anonymous without the expired notice", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    await waitFor(() => expect(status()).toBe("authenticated"));
    responder = () => new Response(null, { status: 204 });

    await userEvent.click(screen.getByRole("button", { name: "signOut" }));

    await waitFor(() => expect(status()).toBe("anonymous"));
    expect(calls).toContain("POST /api/v1/auth/logout/");
    expect(screen.getByTestId("expired").textContent).toBe("false");
  });

  it("refresh re-reads the organization list from the server", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    await waitFor(() => expect(status()).toBe("authenticated"));
    responder = () => json({ ...session, user: { display_name: "새 이름" } });

    await userEvent.click(screen.getByRole("button", { name: "refresh" }));

    await waitFor(() => expect(screen.getByTestId("name").textContent).toBe("새 이름"));
  });

  it("throws a readable error when a component is used outside the provider", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    expect(() => render(<Probe />)).toThrow(/SessionProvider/);
    spy.mockRestore();
  });
});
