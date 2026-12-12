import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { SessionProvider } from "@/lib/session";
import { OrgShell } from "./org-shell";

const push = vi.fn();
const replace = vi.fn();
let pathname = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  usePathname: () => pathname,
  useSearchParams: () => new URLSearchParams(""),
}));
vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a>,
}));

const A = "11111111-1111-4111-8111-111111111111";
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const session = { user_id: "1", user: { display_name: "김서연" }, organizations: [{ id: A, name: "새봄유통", role: "MEMBER" }] };
let list: Array<{ id: string; title: string; updated_at: string }>;
let deletes: string[];

beforeEach(() => {
  push.mockReset();
  replace.mockReset();
  resetCsrfToken();
  deletes = [];
  list = [
    { id: "c1", title: "발주 전에 어떤 승인이 필요한가요?", updated_at: "x" },
    { id: "c2", title: "긴급 구매는 사후 승인이 되나요?", updated_at: "x" },
  ];
  vi.stubGlobal("matchMedia", (query: string) => ({ media: query, matches: false, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      if (url.endsWith("/auth/csrf/")) return json({ csrf_token: "t" });
      if (url.endsWith("/auth/session/")) return json(session);
      if (init.method === "DELETE") {
        deletes.push(url);
        list = list.filter((item) => !url.includes(`/conversations/${item.id}/`));
        return new Response(null, { status: 204 });
      }
      const opened = /\/conversations\/([^/]+)\/$/.exec(url);
      if (opened) return json({ id: opened[1], title: "열린 대화 제목", updated_at: "x", turns: [] });
      if (url.includes("/conversations/")) return json({ results: list, next: null });
      return json({ results: [], next: null, count: 0, previous: null });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const mount = () => render(<SessionProvider><OrgShell orgId={A}><div /></OrgShell></SessionProvider>);

describe("질의 화면 틀: 사이드바 대화 삭제 (DR28)", () => {
  it("deleting the open conversation goes to a new conversation and puts focus on [새 대화]", async () => {
    pathname = `/o/${A}/ask/c1`;
    mount();
    const nav = (await screen.findAllByRole("navigation", { name: "주 메뉴" }))[0];
    await within(nav).findByRole("link", { name: "긴급 구매는 사후 승인이 되나요?" });

    await userEvent.click(within(nav).getByRole("button", { name: "대화 삭제: 발주 전에 어떤 승인이 필요한가요?" }));
    await userEvent.click(screen.getByRole("button", { name: "대화 삭제" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith(`/o/${A}/ask`));
    expect(deletes).toEqual([`/api/v1/organizations/${A}/conversations/c1/`]);
    expect(within(nav).queryByRole("link", { name: "발주 전에 어떤 승인이 필요한가요?" })).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(within(nav).getByRole("link", { name: "새 대화" })));
  });

  it("deleting another conversation leaves the screen where it is, with focus on [새 대화]", async () => {
    pathname = `/o/${A}/ask/c1`;
    mount();
    const nav = (await screen.findAllByRole("navigation", { name: "주 메뉴" }))[0];
    await within(nav).findByRole("link", { name: "긴급 구매는 사후 승인이 되나요?" });

    await userEvent.click(within(nav).getByRole("button", { name: "대화 삭제: 긴급 구매는 사후 승인이 되나요?" }));
    await userEvent.click(screen.getByRole("button", { name: "대화 삭제" }));

    await waitFor(() => expect(within(nav).queryByRole("link", { name: "긴급 구매는 사후 승인이 되나요?" })).toBeNull());
    expect(push).not.toHaveBeenCalled();
    await waitFor(() => expect(document.activeElement).toBe(within(nav).getByRole("link", { name: "새 대화" })));
  });
});
