import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ConversationList } from "./conversation-list";

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...props}>{children}</a>
  ),
}));

const ORG = "11111111-1111-4111-8111-111111111111";
const items = [
  { id: "c1", title: "발주 전에 어떤 승인이 필요한가요?", updated_at: "2026-12-12T01:00:00Z" },
  { id: "c2", title: "긴급 구매는 사후 승인이 되나요?", updated_at: "2026-12-11T01:00:00Z" },
];

describe("ConversationList", () => {
  it("labels the section 지난 대화 and links each title to its conversation", () => {
    render(<ConversationList orgId={ORG} state={{ status: "ready", items, retry: () => undefined }} currentConversationId={null} />);

    expect(screen.getByText("지난 대화")).toBeTruthy();
    expect(screen.getByRole("link", { name: "발주 전에 어떤 승인이 필요한가요?" }).getAttribute("href")).toBe(`/o/${ORG}/ask/c1`);
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("marks the open conversation with aria-current and the bold bordered style, not just a fill", () => {
    render(<ConversationList orgId={ORG} state={{ status: "ready", items, retry: () => undefined }} currentConversationId="c2" />);

    const current = screen.getByRole("link", { name: "긴급 구매는 사후 승인이 되나요?" });
    expect(current.getAttribute("aria-current")).toBe("true");
    expect(current.className).toContain("font-semibold");
    expect(current.className).toContain("shadow-[inset_0_0_0_1px_var(--color-border-control)]");
    expect(screen.getByRole("link", { name: "발주 전에 어떤 승인이 필요한가요?" }).getAttribute("aria-current")).toBeNull();
  });

  it("tells the caller when a conversation is chosen (so a drawer can close)", async () => {
    const onNavigate = vi.fn();
    render(<ConversationList orgId={ORG} state={{ status: "ready", items, retry: () => undefined }} currentConversationId={null} onNavigate={onNavigate} />);

    await userEvent.click(screen.getByRole("link", { name: "긴급 구매는 사후 승인이 되나요?" }));

    expect(onNavigate).toHaveBeenCalledTimes(1);
  });

  it("each row is 44px tall (no dense 32px in the sidebar)", () => {
    render(<ConversationList orgId={ORG} state={{ status: "ready", items, retry: () => undefined }} currentConversationId={null} />);

    expect(screen.getAllByRole("link")[0].className).toContain("min-h-touch-target");
  });

  it("says what the empty list means", () => {
    render(<ConversationList orgId={ORG} state={{ status: "ready", items: [], retry: () => undefined }} currentConversationId={null} />);

    expect(screen.getByText("지난 대화가 없습니다. 질문하면 여기에 남습니다.")).toBeTruthy();
  });

  it("shows busy skeleton rows while loading", () => {
    const { container } = render(<ConversationList orgId={ORG} state={{ status: "loading", items: [], retry: () => undefined }} currentConversationId={null} />);

    expect(container.querySelector("[aria-busy='true']")).not.toBeNull();
  });

  it("offers a retry when the list could not be loaded", async () => {
    const retry = vi.fn();
    render(<ConversationList orgId={ORG} state={{ status: "error", items: [], retry }} currentConversationId={null} />);

    expect(screen.getByText("지난 대화를 불러오지 못했습니다.")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));

    expect(retry).toHaveBeenCalledTimes(1);
  });
});
