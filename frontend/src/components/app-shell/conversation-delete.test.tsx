import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { ConversationList } from "./conversation-list";

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a>,
}));

const ORG = "11111111-1111-4111-8111-111111111111";
const items = [
  { id: "c1", title: "발주 전에 어떤 승인이 필요한가요?", updated_at: "x" },
  { id: "c2", title: "긴급 구매는 사후 승인이 되나요?", updated_at: "x" },
];
let deleteAnswer: () => Response;
let calls: string[];

beforeEach(() => {
  resetCsrfToken();
  calls = [];
  deleteAnswer = () => new Response(null, { status: 204 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push(`${init.method ?? "GET"} ${url}`);
      if (url.endsWith("/auth/csrf/")) return new Response(JSON.stringify({ csrf_token: "t" }));
      return deleteAnswer();
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

function mount(overrides: Partial<React.ComponentProps<typeof ConversationList>> = {}) {
  const remove = vi.fn();
  const onDeleted = vi.fn();
  render(<ConversationList orgId={ORG} state={{ status: "ready", items, retry: () => undefined, remove }} currentConversationId="c1" onDeleted={onDeleted} {...overrides} />);
  return { remove, onDeleted };
}

describe("ConversationList 삭제 (DR1-1, DR26, DR28)", () => {
  it("gives every row a 44px delete button named with its title", () => {
    mount();

    const button = screen.getByRole("button", { name: "대화 삭제: 긴급 구매는 사후 승인이 되나요?" });
    expect(button.className).toContain("w-touch-target");
    expect(screen.getAllByRole("button", { name: /^대화 삭제: / })).toHaveLength(2);
  });

  it("draws the selected outline around the whole row (link and delete icon), as one row, while both stay separate controls", () => {
    mount();

    const link = screen.getByRole("link", { name: "발주 전에 어떤 승인이 필요한가요?" });
    const row = link.closest("li")!;
    expect(row.className).toContain("shadow-[inset_0_0_0_1px_var(--color-border-control)]");
    expect(row.className).toContain("bg-surface-muted");
    expect(within(row).getByRole("button", { name: "대화 삭제: 발주 전에 어떤 승인이 필요한가요?" })).toBeTruthy();
    expect(link.getAttribute("aria-current")).toBe("true");
    // 링크 안에 단추를 넣지 않는다(두 컨트롤이 따로 초점을 받는다).
    expect(link.querySelector("button")).toBeNull();
    // 테두리는 줄 하나에만 그려진다(링크가 또 그리지 않는다).
    expect(link.className).toContain("shadow-none!");
    // 링크의 불투명한 면이 줄의 안쪽 테두리를 가리지 않게 링크 면은 투명이다(실제 스택 스크린샷에서 테두리가 안 보여 더함).
    expect(link.className).toContain("bg-transparent");

    const other = screen.getByRole("link", { name: "긴급 구매는 사후 승인이 되나요?" }).closest("li")!;
    expect(other.className).not.toContain("shadow-[inset");
  });

  it("asks first with the confirmed title, body with the conversation title, cancel and a danger button", async () => {
    mount();

    await userEvent.click(screen.getByRole("button", { name: "대화 삭제: 긴급 구매는 사후 승인이 되나요?" }));

    const dialog = screen.getByRole("alertdialog", { name: "이 대화를 삭제할까요?" });
    expect(within(dialog).getByText('"긴급 구매는 사후 승인이 되나요?"의 질문과 답변이 바로 지워집니다. 되돌릴 수 없습니다.')).toBeTruthy();
    expect(within(dialog).getByRole("button", { name: "취소" })).toBeTruthy();
    expect(within(dialog).getByRole("button", { name: "대화 삭제" }).className).toContain("border-danger");
    expect(document.activeElement).toBe(within(dialog).getByRole("heading", { name: "이 대화를 삭제할까요?" }));
    expect(calls.some((call) => call.startsWith("DELETE"))).toBe(false);
  });

  it("cancels without deleting and hands focus back to the delete button", async () => {
    mount();
    const opener = screen.getByRole("button", { name: "대화 삭제: 긴급 구매는 사후 승인이 되나요?" });
    await userEvent.click(opener);

    await userEvent.click(screen.getByRole("button", { name: "취소" }));

    await waitFor(() => expect(document.activeElement).toBe(opener));
    expect(calls.some((call) => call.startsWith("DELETE"))).toBe(false);
  });

  it("closes with Escape", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "대화 삭제: 긴급 구매는 사후 승인이 되나요?" }));

    await userEvent.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("deletes on the server, removes the row and tells the shell which conversation went", async () => {
    const { remove, onDeleted } = mount();
    await userEvent.click(screen.getByRole("button", { name: "대화 삭제: 긴급 구매는 사후 승인이 되나요?" }));

    await userEvent.click(screen.getByRole("button", { name: "대화 삭제" }));

    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith("c2"));
    expect(calls).toContain(`DELETE /api/v1/organizations/${ORG}/conversations/c2/`);
    expect(remove).toHaveBeenCalledWith("c2");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("keeps the dialog open and says why when the server refuses, and the row stays", async () => {
    deleteAnswer = () => new Response(JSON.stringify({ code: "INTERNAL_ERROR" }), { status: 500, headers: { "Content-Type": "application/problem+json" } });
    const { remove, onDeleted } = mount();
    await userEvent.click(screen.getByRole("button", { name: "대화 삭제: 긴급 구매는 사후 승인이 되나요?" }));

    await userEvent.click(screen.getByRole("button", { name: "대화 삭제" }));

    expect(await screen.findByText("대화를 삭제하지 못했습니다.")).toBeTruthy();
    expect(screen.getByText("잠시 뒤 다시 시도해 주세요.")).toBeTruthy();
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(remove).not.toHaveBeenCalled();
    expect(onDeleted).not.toHaveBeenCalled();
  });

  it("treats a 404 as already gone and removes the row", async () => {
    deleteAnswer = () => new Response(JSON.stringify({ code: "NOT_FOUND" }), { status: 404, headers: { "Content-Type": "application/problem+json" } });
    const { remove, onDeleted } = mount();
    await userEvent.click(screen.getByRole("button", { name: "대화 삭제: 긴급 구매는 사후 승인이 되나요?" }));

    await userEvent.click(screen.getByRole("button", { name: "대화 삭제" }));

    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith("c2"));
    expect(remove).toHaveBeenCalledWith("c2");
  });
});
