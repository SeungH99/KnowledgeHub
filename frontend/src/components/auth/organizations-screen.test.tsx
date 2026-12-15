import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { SessionProvider } from "@/lib/session";
import { OrganizationsScreen } from "./organizations-screen";

const push = vi.fn();
const replace = vi.fn();
let search = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  useSearchParams: () => new URLSearchParams(search),
  usePathname: () => "/organizations",
}));

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const saebom = { id: A, name: "새봄유통", role: "ADMIN" };
const hanbit = { id: B, name: "한빛유통", role: "MEMBER" };
const sessionOf = (...organizations: object[]) => ({ user_id: "1", user: { display_name: "김서연" }, organizations });
const json = (body: unknown, status = 200, type = "application/json") =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });

let answers: Array<() => Response | Promise<Response>>;
let sessionCalls: number;
let logoutAnswer: () => Response;

beforeEach(() => {
  push.mockReset();
  replace.mockReset();
  search = "";
  sessionCalls = 0;
  logoutAnswer = () => new Response(null, { status: 204 });
  resetCsrfToken();
  answers = [() => json(sessionOf(saebom, hanbit))];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.endsWith("/auth/csrf/")) return json({ csrf_token: "t" });
      if (url.endsWith("/auth/logout/")) return logoutAnswer();
      if (url.endsWith("/auth/session/")) {
        const answer = answers[Math.min(sessionCalls, answers.length - 1)];
        sessionCalls += 1;
        return answer();
      }
      return json({});
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const renderScreen = () =>
  render(
    <SessionProvider>
      <OrganizationsScreen />
    </SessionProvider>,
  );

describe("KH-S02 조직 선택", () => {
  it("moves focus to the h1 and lists only the organizations the server returned, each with the user's role", async () => {
    renderScreen();

    const title = screen.getByRole("heading", { level: 1, name: "조직 선택" });
    await screen.findByRole("button", { name: /새봄유통/ });
    expect(title.getAttribute("tabindex")).toBe("-1");
    expect(document.activeElement).toBe(title);
    expect(screen.getByRole("button", { name: /새봄유통/ }).textContent).toContain("ADMIN");
    expect(screen.getByRole("button", { name: /한빛유통/ }).textContent).toContain("MEMBER");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("has a skip link, only the wordmark in the header (no app shell) and 로그아웃 at the right", async () => {
    renderScreen();
    await screen.findByRole("button", { name: /새봄유통/ });

    expect(screen.getByRole("link", { name: "본문으로 건너뛰기" })).toBeTruthy();
    expect(screen.getByRole("main")).toBeTruthy();
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.getByRole("button", { name: "로그아웃" }).className).toContain("text-text-secondary");
  });

  it("while loading shows two skeleton rows, marked busy, and says so for screen readers", () => {
    renderScreen();

    expect(document.querySelector("[aria-busy='true']")).not.toBeNull();
    expect(document.querySelector("[aria-live=polite]")?.textContent).toBe("조직 목록을 불러오는 중");
  });

  it("choosing an organization re-checks the membership with the server, then opens its question screen", async () => {
    const user = userEvent.setup();
    renderScreen();

    await user.click(await screen.findByRole("button", { name: /한빛유통/ }));

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${B}/ask`));
    expect(sessionCalls).toBe(2);
  });

  it("if the chosen organization was revoked meanwhile: refreshes the list, says so, and does not go there", async () => {
    answers = [() => json(sessionOf(saebom, hanbit)), () => json(sessionOf(saebom))];
    const user = userEvent.setup();
    renderScreen();

    await user.click(await screen.findByRole("button", { name: /한빛유통/ }));

    expect(await screen.findByText("선택한 조직을 더 이상 사용할 수 없습니다.")).toBeTruthy();
    expect(screen.getByText("목록을 새로 불러왔습니다. 다른 조직을 선택해 주세요.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /한빛유통/ })).toBeNull();
    expect(screen.getByRole("button", { name: /새봄유통/ })).toBeTruthy();
    expect(push).not.toHaveBeenCalled();
  });

  it("if the refreshed list is empty it falls back to the no-organization state", async () => {
    answers = [() => json(sessionOf(saebom, hanbit)), () => json(sessionOf())];
    const user = userEvent.setup();
    renderScreen();

    await user.click(await screen.findByRole("button", { name: /한빛유통/ }));

    expect(await screen.findByRole("heading", { level: 2, name: "사용할 수 있는 조직이 없습니다." })).toBeTruthy();
    expect(screen.getByRole("button", { name: "로그아웃" })).toBeTruthy();
  });

  it("no organization at all: neutral state with a focusable title and a way out", async () => {
    answers = [() => json(sessionOf())];
    renderScreen();

    const title = await screen.findByRole("heading", { level: 2, name: "사용할 수 있는 조직이 없습니다." });

    await waitFor(() => expect(document.activeElement).toBe(title));
    expect(screen.getByRole("button", { name: "로그아웃" })).toBeTruthy();
  });

  it("a failed lookup shows an alert and a primary 다시 시도 that asks again", async () => {
    answers = [() => { throw new TypeError("Failed to fetch"); }, () => json(sessionOf(saebom))];
    const user = userEvent.setup();
    renderScreen();

    expect(await screen.findByText("조직 목록을 불러오지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("잠시 뒤 다시 시도해 주세요.")).toBeTruthy();
    const retry = screen.getByRole("button", { name: "다시 시도" });
    expect(retry.className).toContain("bg-primary");
    await user.click(retry);

    expect(await screen.findByRole("button", { name: /새봄유통/ })).toBeTruthy();
  });

  it("without a session it goes to the login screen", async () => {
    answers = [() => json({ code: "AUTH_REQUIRED", status: 401 }, 401, "application/problem+json")];
    renderScreen();

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
  });

  it("로그아웃 ends the session and returns to the login screen", async () => {
    const user = userEvent.setup();
    renderScreen();
    await screen.findByRole("button", { name: /새봄유통/ });

    await user.click(screen.getByRole("button", { name: "로그아웃" }));

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
  });

  it("a failed 로그아웃 says so and stays on the screen", async () => {
    logoutAnswer = () => json({ code: "INTERNAL_ERROR", status: 500 }, 500, "application/problem+json");
    const user = userEvent.setup();
    renderScreen();
    await screen.findByRole("button", { name: /새봄유통/ });

    await user.click(screen.getByRole("button", { name: "로그아웃" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("로그아웃하지 못했습니다.");
    expect(alert.textContent).toContain("잠시 뒤 다시 시도해 주세요.");
    expect(replace).not.toHaveBeenCalled();
  });

  it("a failed 로그아웃 from the no-organization state says so too", async () => {
    answers = [() => json(sessionOf())];
    logoutAnswer = () => json({ code: "INTERNAL_ERROR", status: 500 }, 500, "application/problem+json");
    const user = userEvent.setup();
    renderScreen();
    await screen.findByRole("heading", { level: 2, name: "사용할 수 있는 조직이 없습니다." });
    await user.click(screen.getByRole("button", { name: "로그아웃" }));

    expect((await screen.findByRole("alert")).textContent).toContain("로그아웃하지 못했습니다.");
    expect(replace).not.toHaveBeenCalled();
  });

  it("explains a redirect from an organization the user no longer belongs to", async () => {
    search = "revoked=1";
    renderScreen();

    expect(await screen.findByText("선택한 조직을 더 이상 사용할 수 없습니다.")).toBeTruthy();
  });
});

describe("KH-S02 entered from the sidebar's 조직 전환", () => {
  beforeEach(() => {
    search = `from=switch&current=${A}`;
  });

  it("marks the current organization in words as well as with a filled, bordered row", async () => {
    renderScreen();

    const current = await screen.findByRole("button", { name: /새봄유통/ });
    expect(current.getAttribute("aria-current")).toBe("true");
    expect(within(current).getByText("현재 조직")).toBeTruthy();
    expect(current.className).toContain("bg-surface-muted");
    expect(screen.getByRole("button", { name: /한빛유통/ }).getAttribute("aria-current")).toBeNull();
  });

  it("offers [취소] that goes back to the current organization without switching", async () => {
    const user = userEvent.setup();
    renderScreen();
    await screen.findByRole("button", { name: /새봄유통/ });

    await user.click(screen.getByRole("button", { name: "취소" }));

    expect(push).toHaveBeenCalledWith(`/o/${A}/ask`);
  });

  it("has no [취소] when the screen is reached right after logging in", async () => {
    search = "";
    renderScreen();
    await screen.findByRole("button", { name: /새봄유통/ });

    expect(screen.queryByRole("button", { name: "취소" })).toBeNull();
  });
});
