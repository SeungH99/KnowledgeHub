import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { SessionProvider } from "@/lib/session";
import { OrgShell, useOrg } from "./org-shell";

const push = vi.fn();
const replace = vi.fn();
let pathname = "";
let search = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  usePathname: () => pathname,
  useSearchParams: () => new URLSearchParams(search),
}));
vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a>,
}));

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const admin = { id: A, name: "새봄유통", role: "ADMIN" };
const demo = { id: A, name: "새봄유통", role: "DEMO" };
const hanbitDemo = { id: B, name: "한빛유통", role: "DEMO" };
const sessionOf = (name: string, ...organizations: object[]) => ({ user_id: "1", user: { display_name: name }, organizations });
const json = (body: unknown, status = 200, type = "application/json") =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });

let sessionAnswer: () => Response;
let conversationsAnswer: () => Response;
let calls: string[];
let demoLoginAnswer: () => Response;

beforeEach(() => {
  push.mockReset();
  replace.mockReset();
  pathname = `/o/${A}/ask`;
  search = "";
  calls = [];
  demoLoginAnswer = () => json(sessionOf("체험 한빛유통", hanbitDemo));
  resetCsrfToken();
  sessionAnswer = () => json(sessionOf("김서연", admin));
  conversationsAnswer = () => json({ results: [], next: null });
  vi.stubGlobal("matchMedia", (query: string) => ({ media: query, matches: false, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push(`${init.method ?? "GET"} ${url}`);
      if (url.endsWith("/auth/csrf/")) return json({ csrf_token: "t" });
      if (url.endsWith("/auth/session/")) return sessionAnswer();
      if (url.endsWith("/auth/logout/")) return new Response(null, { status: 204 });
      if (url.endsWith("/auth/demo-login/")) return demoLoginAnswer();
      if (url.includes("/conversations/")) return conversationsAnswer();
      return json({});
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

function WhoAmI() {
  const { org, session } = useOrg();
  return <h1>{`${org.name}/${org.role}/${session.user.display_name}`}</h1>;
}
const mount = (orgId = A) =>
  render(
    <SessionProvider>
      <OrgShell orgId={orgId}>
        <WhoAmI />
      </OrgShell>
    </SessionProvider>,
  );

describe("OrgShell guard", () => {
  it("shows the screen inside the shell, with the organization and user for the page", async () => {
    mount();

    expect(await screen.findByRole("heading", { name: "새봄유통/ADMIN/김서연" })).toBeTruthy();
    expect(screen.getByRole("main")).toBeTruthy();
  });

  it("shows nothing of the organization while the session is being checked", () => {
    mount();

    expect(screen.queryByRole("main")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("불러오는 중");
  });

  it("sends a visitor without a session to the login screen and remembers where they were", async () => {
    sessionAnswer = () => json({ code: "AUTH_REQUIRED", status: 401 }, 401, "application/problem+json");
    pathname = `/o/${A}/documents`;
    mount();

    await waitFor(() => expect(replace).toHaveBeenCalledWith(`/login?next=${encodeURIComponent(`/o/${A}/documents`)}`));
  });

  it("when the session expires mid-use, goes to the login screen with the expired notice and the return place", async () => {
    mount();
    await screen.findByRole("heading", { name: /새봄유통/ });

    conversationsAnswer = () => json({ code: "AUTH_REQUIRED", status: 401 }, 401, "application/problem+json");
    sessionAnswer = () => json({ code: "AUTH_REQUIRED", status: 401 }, 401, "application/problem+json");
    const { apiRequest } = await import("@/lib/api/client");
    await apiRequest(`/organizations/${A}/conversations/`).catch(() => undefined);

    await waitFor(() => expect(replace).toHaveBeenCalledWith(`/login?expired=1&next=${encodeURIComponent(`/o/${A}/ask`)}`));
  });

  it("does not reveal an organization the user does not belong to: back to the list with the neutral notice", async () => {
    mount(B);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/organizations?revoked=1"));
    expect(screen.queryByRole("main")).toBeNull();
  });

  it("offers a retry when the session check itself failed", async () => {
    sessionAnswer = () => { throw new TypeError("Failed to fetch"); };
    mount();

    expect(await screen.findByText("서버에 연결하지 못했습니다.")).toBeTruthy();
    sessionAnswer = () => json(sessionOf("김서연", admin));
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));

    expect(await screen.findByRole("heading", { name: /새봄유통/ })).toBeTruthy();
  });
});

describe("OrgShell wiring", () => {
  it("uses the chat layout on the question screen and the explorer layout on the document screens (DR31)", async () => {
    const { container, unmount } = mount();
    await screen.findByRole("heading", { name: /새봄유통/ });
    expect(container.querySelector("[data-shell=sidebar]")).not.toBeNull();
    unmount();

    pathname = `/o/${A}/documents`;
    const second = mount();
    await screen.findByRole("heading", { name: /새봄유통/ });
    expect(second.container.querySelector("[data-slot=explorer-tree]")).not.toBeNull();
    expect(second.container.querySelector("[data-shell=sidebar]")).toBeNull();
  });

  it("uses the explorer layout for the editor (rail + folded tree), but the chat layout for the document detail", async () => {
    pathname = `/o/${A}/documents/d1/edit`;
    const editor = mount();
    await screen.findByRole("heading", { name: /새봄유통/ });
    expect(editor.container.querySelector("[data-slot=explorer-tree]")).not.toBeNull();
    expect(editor.container.querySelector("[data-shell=sidebar]")).toBeNull();
    editor.unmount();

    pathname = `/o/${A}/documents/d1`;
    const detail = mount();
    await screen.findByRole("heading", { name: /새봄유통/ });
    expect(detail.container.querySelector("[data-shell=sidebar]")).not.toBeNull();
  });

  it("signing out ends the session and goes to the login screen", async () => {
    mount();
    await screen.findByRole("heading", { name: /새봄유통/ });

    const sidebar = document.querySelector("[data-shell=sidebar]") as HTMLElement;
    await userEvent.click(within(sidebar).getByRole("button", { name: "로그아웃" }));

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
    expect(calls).toContain("POST /api/v1/auth/logout/");
    // 사용자가 직접 나간 것이므로 "보던 화면으로 돌아가기"를 붙이지 않는다.
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(replace.mock.calls.map(([target]) => target)).toEqual(["/login"]);
  });

  it("switching to another demo account signs in as it and opens its first screen", async () => {
    sessionAnswer = () => json(sessionOf("체험 구매팀", demo));
    mount();
    await screen.findByRole("heading", { name: /새봄유통/ });
    const user = userEvent.setup();
    const sidebar = document.querySelector("[data-shell=sidebar]") as HTMLElement;

    await user.click(sidebar.querySelector("button[aria-haspopup=menu]") as HTMLElement);
    await user.click(screen.getByRole("menuitemradio", { name: "한빛유통" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${B}/ask`));
    expect(calls).toContain("POST /api/v1/auth/demo-login/");
    // 새 계정에는 옛 조직이 없지만 그건 "철회"가 아니다. 가드가 조직 선택으로 끌고 가면 안 된다.
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(replace).not.toHaveBeenCalled();
  });

  it("after a switch inside the same organization the guard still works: a later session expiry goes to the login screen", async () => {
    sessionAnswer = () => json(sessionOf("체험 구매팀", demo));
    demoLoginAnswer = () => json(sessionOf("체험 영업팀", demo));
    mount();
    await screen.findByRole("heading", { name: /새봄유통/ });
    const user = userEvent.setup();
    const sidebar = document.querySelector("[data-shell=sidebar]") as HTMLElement;
    await user.click(sidebar.querySelector("button[aria-haspopup=menu]") as HTMLElement);
    await user.click(screen.getByRole("menuitemradio", { name: "새봄유통 영업팀" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${A}/ask`));
    expect(replace).not.toHaveBeenCalled();

    conversationsAnswer = () => json({ code: "AUTH_REQUIRED", status: 401 }, 401, "application/problem+json");
    const { apiRequest } = await import("@/lib/api/client");
    await apiRequest(`/organizations/${A}/conversations/`).catch(() => undefined);

    await waitFor(() => expect(replace).toHaveBeenCalledWith(`/login?expired=1&next=${encodeURIComponent(`/o/${A}/ask`)}`));
  });
});
