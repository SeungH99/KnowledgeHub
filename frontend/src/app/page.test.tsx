import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { SessionProvider } from "@/lib/session";
import Home from "./page";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }) }));

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const org = (id: string) => ({ id, name: "조직", role: "MEMBER" });
const json = (body: unknown, status = 200, type = "application/json") =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });
let answer: () => Response;

beforeEach(() => {
  replace.mockReset();
  resetCsrfToken();
  vi.stubGlobal("fetch", vi.fn(async () => answer()));
});
afterEach(() => vi.unstubAllGlobals());

const mount = () => render(<SessionProvider><Home /></SessionProvider>);
const session = (...organizations: object[]) => json({ user_id: "1", user: { display_name: "김" }, organizations });

describe("home route: only decides where to go (라우팅 가드)", () => {
  it("sends a visitor without a session to the login screen", async () => {
    answer = () => json({ code: "AUTH_REQUIRED", status: 401 }, 401, "application/problem+json");
    mount();

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
  });

  it("sends a user with one organization to its question screen", async () => {
    answer = () => session(org(A));
    mount();

    await waitFor(() => expect(replace).toHaveBeenCalledWith(`/o/${A}/ask`));
  });

  it("sends a user with several organizations to organization selection", async () => {
    answer = () => session(org(A), org(B));
    mount();

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/organizations"));
  });

  it("sends a user without any organization to the selection screen, which explains it", async () => {
    answer = () => session();
    mount();

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/organizations"));
  });

  it("says it is loading while it decides, and offers a retry if the server cannot be reached", async () => {
    answer = () => { throw new TypeError("Failed to fetch"); };
    mount();

    expect(screen.getByRole("status").textContent).toBe("불러오는 중");
    expect(await screen.findByRole("button", { name: "다시 시도" })).toBeTruthy();
    expect(replace).not.toHaveBeenCalled();
  });
});
