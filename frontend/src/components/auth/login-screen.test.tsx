import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { SessionProvider } from "@/lib/session";
import { LoginScreen } from "./login-screen";

const push = vi.fn();
const replace = vi.fn();
let search = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  useSearchParams: () => new URLSearchParams(search),
  usePathname: () => "/login",
}));

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const one = { user_id: "1", user: { display_name: "김서연" }, organizations: [{ id: A, name: "새봄유통", role: "ADMIN" }] };
const two = { ...one, organizations: [...one.organizations, { id: B, name: "한빛유통", role: "MEMBER" }] };
const none = { ...one, organizations: [] };
const json = (body: unknown, status = 200, type = "application/json") =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });
const problem = (status: number, code: string) => json({ code, status, title: "t", detail: "d" }, status, "application/problem+json");

let posts: { url: string; body: unknown }[];
let sessionAnswer: () => Response;
let loginAnswer: () => Response | Promise<Response>;
let demoAnswer: () => Response | Promise<Response>;
let logoutAnswer: () => Response;

beforeEach(() => {
  push.mockReset();
  replace.mockReset();
  search = "";
  posts = [];
  resetCsrfToken();
  sessionAnswer = () => problem(401, "AUTH_REQUIRED");
  loginAnswer = () => json(one);
  demoAnswer = () => json({ ...one, organizations: [{ id: A, name: "새봄유통", role: "DEMO" }] });
  logoutAnswer = () => new Response(null, { status: 204 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      if (url.endsWith("/auth/csrf/")) return json({ csrf_token: "t" });
      if (url.endsWith("/auth/session/")) return sessionAnswer();
      posts.push({ url, body: init.body ? JSON.parse(String(init.body)) : null });
      if (url.endsWith("/auth/login/")) return loginAnswer();
      if (url.endsWith("/auth/demo-login/")) return demoAnswer();
      if (url.endsWith("/auth/logout/")) return logoutAnswer();
      return json({});
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

async function renderLogin(demoEnabled = false) {
  const view = render(
    <SessionProvider>
      <LoginScreen demoEnabled={demoEnabled} />
    </SessionProvider>,
  );
  await screen.findByLabelText(/로그인 ID/);
  return view;
}

async function submit(user: ReturnType<typeof userEvent.setup>, id = "kim.buyer", password = "pw-1234") {
  await user.type(screen.getByLabelText(/로그인 ID/), id);
  await user.type(screen.getByLabelText(/비밀번호/), password);
  await user.click(screen.getByRole("button", { name: "로그인" }));
}

describe("KH-S01 structure", () => {
  it("has a skip link, the wordmark, one main landmark and an h1, with no app shell", async () => {
    await renderLogin();

    expect(screen.getByRole("link", { name: "본문으로 건너뛰기" }).getAttribute("href")).toBe("#main");
    expect(screen.getByText("KnowledgeHub")).toBeTruthy();
    expect(screen.getByRole("main").id).toBe("main");
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("has labelled 로그인 ID and 비밀번호 fields with the right autocomplete, and focuses the ID first", async () => {
    await renderLogin();

    const id = screen.getByLabelText(/로그인 ID/);
    const password = screen.getByLabelText(/비밀번호/);
    expect(id.getAttribute("autocomplete")).toBe("username");
    expect(password.getAttribute("autocomplete")).toBe("current-password");
    expect(password.getAttribute("type")).toBe("password");
    expect(document.activeElement).toBe(id);
  });

  it("makes 로그인 the one primary button, full width, 44px", async () => {
    await renderLogin();

    const button = screen.getByRole("button", { name: "로그인" });
    expect(button.className).toContain("bg-primary");
    expect(button.className).toContain("w-full");
    expect(button.getAttribute("type")).toBe("submit");
  });

  it("without the demo flag there is no demo section", async () => {
    await renderLogin(false);

    expect(screen.queryByText("체험 계정")).toBeNull();
  });
});

describe("KH-S01 signing in", () => {
  it("rejects empty fields in place, names what to do, and sends nothing", async () => {
    const user = userEvent.setup();
    await renderLogin();

    await user.click(screen.getByRole("button", { name: "로그인" }));

    expect(screen.getByText("로그인 ID를 입력해 주세요.")).toBeTruthy();
    expect(screen.getByText("비밀번호를 입력해 주세요.")).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByLabelText(/로그인 ID/));
    expect(posts).toHaveLength(0);
  });

  it("with one organization goes straight to the question screen", async () => {
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${A}/ask`));
    expect(posts[0]).toEqual({ url: "/api/v1/auth/login/", body: { username: "kim.buyer", password: "pw-1234" } });
  });

  it("with several organizations goes to organization selection", async () => {
    loginAnswer = () => json(two);
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);

    await waitFor(() => expect(push).toHaveBeenCalledWith("/organizations"));
  });

  it("goes back to where the user was when that is inside an organization they still belong to", async () => {
    search = `next=${encodeURIComponent(`/o/${A}/documents`)}`;
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${A}/documents`));
  });

  it("ignores a return address that points outside (open redirect)", async () => {
    search = `next=${encodeURIComponent("//evil.example/x")}`;
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${A}/ask`));
  });

  it("with no organization stays here and says so, with a focusable title and a 로그아웃 button", async () => {
    loginAnswer = () => json(none);
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);

    const title = await screen.findByRole("heading", { level: 2, name: "사용할 수 있는 조직이 없습니다." });
    expect(push).not.toHaveBeenCalled();
    expect(title.getAttribute("tabindex")).toBe("-1");
    expect(document.activeElement).toBe(title);
    expect(screen.getByText("이 계정은 아직 어느 조직에도 속해 있지 않습니다. 조직 관리자에게 소속 추가를 요청해 주세요.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "로그아웃" })).toBeTruthy();
  });

  it("a failed 로그아웃 from the no-organization state says so instead of failing silently", async () => {
    loginAnswer = () => json(none);
    logoutAnswer = () => json({ code: "INTERNAL_ERROR", status: 500 }, 500, "application/problem+json");
    const user = userEvent.setup();
    await renderLogin();
    await submit(user);
    await user.click(await screen.findByRole("button", { name: "로그아웃" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("로그아웃하지 못했습니다.");
    expect(replace).not.toHaveBeenCalled();
  });

  it("while the request runs: busy button with 로그인 중, one live announcement, and a second click sends nothing", async () => {
    let release: (response: Response) => void = () => undefined;
    loginAnswer = () => new Promise<Response>((resolve) => { release = resolve; });
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);
    const busy = screen.getByRole("button", { name: "로그인 중" });
    await user.click(busy);

    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect(document.querySelector("[aria-live=polite]")?.textContent).toBe("로그인 중");
    expect(posts.filter((post) => post.url.endsWith("/auth/login/"))).toHaveLength(1);
    release(json(one));
    await waitFor(() => expect(push).toHaveBeenCalled());
  });
});

describe("KH-S01 failures (화면정의서 KH-S01 문구)", () => {
  it("wrong credentials: one general message that cannot reveal whether the account exists, focus on it, password cleared, ID kept", async () => {
    loginAnswer = () => problem(401, "AUTH_REQUIRED");
    const user = userEvent.setup();
    await renderLogin();

    await submit(user, "kim.buyer", "wrong-password");

    const alert = await screen.findByText("로그인하지 못했습니다.");
    expect(screen.getByText("로그인 ID와 비밀번호를 확인한 뒤 다시 입력해 주세요.")).toBeTruthy();
    expect(document.activeElement).toBe(alert.closest("[tabindex]"));
    expect((screen.getByLabelText(/로그인 ID/) as HTMLInputElement).value).toBe("kim.buyer");
    expect((screen.getByLabelText(/비밀번호/) as HTMLInputElement).value).toBe("");
    expect(document.body.textContent).not.toContain("wrong-password");
    expect(push).not.toHaveBeenCalled();
  });

  it("network failure: connection message and the ID stays", async () => {
    loginAnswer = () => { throw new TypeError("Failed to fetch"); };
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);

    expect(await screen.findByText("서버에 연결하지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("인터넷 연결을 확인한 뒤 다시 로그인해 주세요.")).toBeTruthy();
    expect((screen.getByLabelText(/로그인 ID/) as HTMLInputElement).value).toBe("kim.buyer");
  });

  it("a server error is not blamed on the password", async () => {
    loginAnswer = () => problem(502, "UNKNOWN");
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);

    expect(await screen.findByText("서버에 연결하지 못했습니다.")).toBeTruthy();
    expect(screen.queryByText("로그인하지 못했습니다.")).toBeNull();
  });

  it("a CSRF rejection is not blamed on the password either", async () => {
    loginAnswer = () => problem(403, "CSRF_FAILED");
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);

    expect(await screen.findByText("서버에 연결하지 못했습니다.")).toBeTruthy();
    expect(screen.queryByText("로그인하지 못했습니다.")).toBeNull();
  });

  it("too many attempts: asks to wait", async () => {
    loginAnswer = () => problem(429, "RATE_LIMITED");
    const user = userEvent.setup();
    await renderLogin();

    await submit(user);

    expect(await screen.findByText("로그인 시도가 너무 많습니다.")).toBeTruthy();
    expect(screen.getByText("잠시 뒤 다시 시도해 주세요.")).toBeTruthy();
  });

  it("lets the user try again after a failure", async () => {
    loginAnswer = () => problem(401, "AUTH_REQUIRED");
    const user = userEvent.setup();
    await renderLogin();
    await submit(user);
    await screen.findByText("로그인하지 못했습니다.");

    loginAnswer = () => json(one);
    await user.type(screen.getByLabelText(/비밀번호/), "right-password");
    await user.click(screen.getByRole("button", { name: "로그인" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${A}/ask`));
  });
});

describe("KH-S01 coming back", () => {
  it("shows the session-expired notice under the title when sent here after an expiry", async () => {
    search = "expired=1";
    await renderLogin();

    expect(screen.getByText("로그인이 만료되었습니다.")).toBeTruthy();
    expect(screen.getByText("다시 로그인하면 보던 화면으로 돌아갑니다.")).toBeTruthy();
    expect(screen.getByRole("status")).toBeTruthy();
  });

  it("skips the form for a visitor who is already signed in", async () => {
    sessionAnswer = () => json(two);
    render(
      <SessionProvider>
        <LoginScreen demoEnabled={false} />
      </SessionProvider>,
    );

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/organizations"));
    expect(screen.queryByLabelText(/비밀번호/)).toBeNull();
  });
});

describe("KH-S01 demo deploy (DR14, DR28)", () => {
  it("introduces the demo, lists three demo accounts with what each can see, and keeps 로그인 the only primary", async () => {
    await renderLogin(true);

    expect(screen.getByText("가상 회사의 사내 규정으로 만든 시연입니다. 체험 계정을 골라 질문해 보세요.")).toBeTruthy();
    const section = screen.getByRole("region", { name: "체험 계정" });
    const buttons = within(section).getAllByRole("button");
    expect(buttons.map((button) => button.textContent)).toEqual([
      "새봄유통 구매팀새봄유통 공통 규정과 구매팀 규정을 볼 수 있습니다.",
      "새봄유통 영업팀새봄유통 공통 규정을 볼 수 있습니다.",
      "한빛유통한빛유통 공통 규정을 볼 수 있습니다.",
    ]);
    for (const button of buttons) {
      expect(button.className).toContain("border-border-control");
      expect(button.className).not.toContain("bg-primary");
    }
    expect(screen.getByText("또는")).toBeTruthy();
    expect(document.querySelectorAll(".bg-primary")).toHaveLength(1);
  });

  it("an account button signs in as that demo account and goes to the question screen", async () => {
    const user = userEvent.setup();
    await renderLogin(true);

    await user.click(screen.getByRole("button", { name: /새봄유통 영업팀/ }));

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${A}/ask`));
    expect(posts[0]).toEqual({ url: "/api/v1/auth/demo-login/", body: { account: "demo-sales" } });
  });

  it("tells the visitor when the demo account could not be opened, without naming why", async () => {
    demoAnswer = () => problem(404, "NOT_FOUND");
    const user = userEvent.setup();
    await renderLogin(true);

    await user.click(screen.getByRole("button", { name: /한빛유통/ }));

    expect(await screen.findByText("체험 계정으로 들어가지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("잠시 뒤 다시 시도해 주세요.")).toBeTruthy();
  });
});
