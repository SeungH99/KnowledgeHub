import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { SessionExpiredDialog } from "./session-dialog";

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a>,
}));

beforeEach(() => {
  resetCsrfToken();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      url.endsWith("/auth/csrf/")
        ? new Response(JSON.stringify({ csrf_token: "t" }))
        : new Response(JSON.stringify({ code: "AUTH_REQUIRED" }), { status: 401, headers: { "Content-Type": "application/problem+json" } }),
    ),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("SessionExpiredDialog 다시 열 때", () => {
  it("starts clean the second time it opens: no old failure alert and an empty password", async () => {
    const { rerender } = render(<SessionExpiredDialog open returnTo="/o/x/ask" onSignedIn={() => undefined} />);
    const dialog = screen.getByRole("dialog", { name: "로그인이 만료되었습니다." });
    await userEvent.type(within(dialog).getByLabelText(/로그인 ID/), "kim.buyer");
    await userEvent.type(within(dialog).getByLabelText(/비밀번호/), "wrong{Enter}");
    expect(await within(dialog).findByText("로그인하지 못했습니다.")).toBeTruthy();
    await userEvent.type(within(dialog).getByLabelText(/비밀번호/), "남은 글자");

    rerender(<SessionExpiredDialog open={false} returnTo="/o/x/ask" onSignedIn={() => undefined} />);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    rerender(<SessionExpiredDialog open returnTo="/o/x/ask" onSignedIn={() => undefined} />);

    const reopened = await screen.findByRole("dialog", { name: "로그인이 만료되었습니다." });
    expect(within(reopened).queryByText("로그인하지 못했습니다.")).toBeNull();
    expect((within(reopened).getByLabelText(/비밀번호/) as HTMLInputElement).value).toBe("");
  });
});
