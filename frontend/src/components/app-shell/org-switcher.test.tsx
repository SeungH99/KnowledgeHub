import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { OrgSwitcher } from "./org-switcher";

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...props}>{children}</a>
  ),
}));

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const saebom: Organization = { id: A, name: "새봄유통", role: "ADMIN" };
const hanbit: Organization = { id: B, name: "한빛유통", role: "MEMBER" };
const session = (organizations: Organization[], displayName = "김서연"): Session => ({ user_id: "1", user: { display_name: displayName }, organizations });

describe("OrgSwitcher: 사이드바 아래 조직 전환 (DR1)", () => {
  it("shows the organization name and the role together", () => {
    render(<OrgSwitcher session={session([saebom, hanbit])} org={saebom} onSwitchDemo={async () => undefined} />);

    expect(screen.getByText("새봄유통")).toBeTruthy();
    expect(screen.getByText("ADMIN")).toBeTruthy();
  });

  it("with several organizations it is a link into organization selection that remembers it came from the sidebar and which organization is current", () => {
    render(<OrgSwitcher session={session([saebom, hanbit])} org={saebom} onSwitchDemo={async () => undefined} />);

    const link = screen.getByRole("link", { name: "새봄유통 ADMIN, 조직 전환" });
    expect(link.getAttribute("href")).toBe(`/organizations?from=switch&current=${A}`);
  });

  it("keeps the role words readable on the hover surface (text-secondary, not text-muted)", () => {
    render(<OrgSwitcher session={session([saebom, hanbit])} org={saebom} onSwitchDemo={async () => undefined} />);

    expect(screen.getByText("ADMIN").className).toContain("group-hover:text-text-secondary");
  });

  it("with a single organization there is nothing to switch to: plain text, no control", () => {
    render(<OrgSwitcher session={session([saebom])} org={saebom} onSwitchDemo={async () => undefined} />);

    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("새봄유통")).toBeTruthy();
  });
});

describe("OrgSwitcher for a demo account (체험 계정 전환, DR14·DR29)", () => {
  const demoOrg: Organization = { id: A, name: "새봄유통", role: "DEMO" };
  const demoSession = session([demoOrg], "체험 구매팀");

  it("opens a menu of the three demo accounts, the current one checked", async () => {
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={async () => undefined} />);

    const trigger = screen.getByRole("button", { name: "새봄유통 DEMO, 체험 계정 전환" });
    expect(trigger.getAttribute("aria-haspopup")).toBe("menu");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    await userEvent.click(trigger);

    const menu = screen.getByRole("menu");
    const items = within(menu).getAllByRole("menuitemradio");
    expect(items.map((item) => item.textContent)).toEqual(["새봄유통 구매팀", "새봄유통 영업팀", "한빛유통"]);
    expect(items.map((item) => item.getAttribute("aria-checked"))).toEqual(["true", "false", "false"]);
    expect(items[0].querySelector("svg")).not.toBeNull();
    expect(items[1].querySelector("svg")).toBeNull();
  });

  it("switches at once when another account is picked", async () => {
    const onSwitchDemo = vi.fn(async () => undefined);
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={onSwitchDemo} />);
    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));

    await userEvent.click(screen.getByRole("menuitemradio", { name: "한빛유통" }));

    expect(onSwitchDemo).toHaveBeenCalledWith("demo-hanbit");
  });

  it("picking the current account only closes the menu", async () => {
    const onSwitchDemo = vi.fn(async () => undefined);
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={onSwitchDemo} />);
    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));

    await userEvent.click(screen.getByRole("menuitemradio", { name: "새봄유통 구매팀" }));

    expect(onSwitchDemo).not.toHaveBeenCalled();
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("moves with the arrow keys, closes on Esc and returns focus to the trigger", async () => {
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={async () => undefined} />);
    const user = userEvent.setup();
    const trigger = screen.getByRole("button", { name: /체험 계정 전환/ });
    await user.click(trigger);

    const items = screen.getAllByRole("menuitemradio");
    expect(document.activeElement).toBe(items[0]);
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(items[1]);
    await user.keyboard("{End}");
    expect(document.activeElement).toBe(items[2]);
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(items[0]);
    await user.keyboard("{Escape}");

    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("closes when focus leaves the menu with Tab", async () => {
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={async () => undefined} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /체험 계정 전환/ }));

    await user.tab();

    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("stays open when focus leaves with no related target (mousedown in Safari and Firefox on macOS), so the click still lands", async () => {
    const onSwitchDemo = vi.fn(async () => undefined);
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={onSwitchDemo} />);
    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));
    const target = screen.getByRole("menuitemradio", { name: "한빛유통" });

    fireEvent.blur(screen.getAllByRole("menuitemradio")[0], { relatedTarget: null });
    expect(screen.getByRole("menu")).toBeTruthy();
    await userEvent.click(target);

    expect(onSwitchDemo).toHaveBeenCalledWith("demo-hanbit");
  });

  it("closes when the pointer goes down outside the menu", async () => {
    render(
      <>
        <p>바깥</p>
        <OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={async () => undefined} />
      </>,
    );
    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));

    fireEvent.pointerDown(screen.getByText("바깥"));

    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("does not close on a pointer press inside the menu", async () => {
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={async () => undefined} />);
    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));

    fireEvent.pointerDown(screen.getByRole("menuitemradio", { name: "한빛유통" }));

    expect(screen.getByRole("menu")).toBeTruthy();
  });

  it("sends one request when an item is double clicked", async () => {
    let release: () => void = () => undefined;
    const onSwitchDemo = vi.fn(() => new Promise<void>((resolve) => { release = resolve; }));
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={onSwitchDemo} />);
    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));

    await userEvent.dblClick(screen.getByRole("menuitemradio", { name: "한빛유통" }));

    expect(onSwitchDemo).toHaveBeenCalledTimes(1);
    release();
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
  });

  it("every menu row is 44px tall", async () => {
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={async () => undefined} />);
    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));

    for (const item of screen.getAllByRole("menuitemradio")) expect(item.className).toContain("min-h-touch-target");
  });
});

describe("OrgSwitcher when switching fails", () => {
  const demoOrg: Organization = { id: A, name: "새봄유통", role: "DEMO" };
  const demoSession = session([demoOrg], "체험 구매팀");

  it("says so with an alert and a recovery line instead of failing silently", async () => {
    const { NetworkError } = await import("@/lib/api/client");
    const onSwitchDemo = vi.fn(async () => {
      throw new NetworkError();
    });
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={onSwitchDemo} />);
    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));

    await userEvent.click(screen.getByRole("menuitemradio", { name: "한빛유통" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("체험 계정을 바꾸지 못했습니다.");
    expect(alert.textContent).toContain("인터넷 연결을 확인한 뒤 다시 시도해 주세요.");
  });

  it("clears the notice when the user tries again", async () => {
    const onSwitchDemo = vi.fn().mockRejectedValueOnce(new Error("x")).mockResolvedValueOnce(undefined);
    render(<OrgSwitcher session={demoSession} org={demoOrg} onSwitchDemo={onSwitchDemo} />);
    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));
    await userEvent.click(screen.getByRole("menuitemradio", { name: "한빛유통" }));
    await screen.findByRole("alert");

    await userEvent.click(screen.getByRole("button", { name: /체험 계정 전환/ }));
    await userEvent.click(screen.getByRole("menuitemradio", { name: "한빛유통" }));

    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });
});
