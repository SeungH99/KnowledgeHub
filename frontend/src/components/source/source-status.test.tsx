import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AnswerView } from "@/components/ask/answer-view";
import { RESULT } from "./source-test-support";
import { SourceStatusContext, type SourceStatus } from "./source-status";

const status = (over: Partial<SourceStatus> = {}): SourceStatus => ({ isActive: () => false, isUnavailable: () => false, ...over });
const view = (value: SourceStatus, onOpen = vi.fn()) =>
  render(
    <SourceStatusContext.Provider value={value}>
      <AnswerView result={RESULT} turnId="t1" onOpenCitation={onOpen} />
    </SourceStatusContext.Provider>,
  );

describe("답 안 번호 표식과 출처 목록의 열림·확인 불가 표기 (DR9)", () => {
  it("passes the turn id with the citation so the panel address can name the turn", async () => {
    const onOpen = vi.fn();
    view(status(), onOpen);

    await userEvent.click(screen.getByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }));

    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ turnId: "t1", number: 1, citation: expect.objectContaining({ id: "c1" }) }));
  });

  it("marks the open source's marker as pressed", () => {
    view(status({ isActive: (turn, id) => turn === "t1" && id === "c2" }));

    expect(screen.getByRole("button", { name: "출처 2, 거래처 관리 매뉴얼 3. 거래처 등록" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }).getAttribute("aria-pressed")).toBe("false");
  });

  it("turns an unavailable source's marker and list item into '확인 불가' without the document name", () => {
    view(status({ isUnavailable: (turn, id) => turn === "t1" && id === "c1" }));

    expect(screen.queryByRole("button", { name: /구매 승인 절차/ })).toBeNull();
    const marker = screen.getAllByRole("button", { name: "출처 1, 확인 불가" });
    expect(marker).toHaveLength(2); // 번호 표식 + 출처 목록 항목
    expect(screen.queryByText("구매 승인 절차")).toBeNull();
    expect(screen.getAllByRole("button", { name: /출처 2, 거래처 관리 매뉴얼/ })).toHaveLength(2);
  });

  it("drops the all-verified line once any source cannot be confirmed (DR28)", () => {
    const { rerender } = view(status());
    expect(screen.getByText("모든 문장을 원문 인용으로 확인했습니다")).toBeTruthy();

    rerender(
      <SourceStatusContext.Provider value={status({ isUnavailable: (_t, id) => id === "c3" })}>
        <AnswerView result={RESULT} turnId="t1" onOpenCitation={() => undefined} />
      </SourceStatusContext.Provider>,
    );
    expect(screen.queryByText("모든 문장을 원문 인용으로 확인했습니다")).toBeNull();
  });

  it("shows no hover preview for an unavailable marker (it would name the document)", async () => {
    view(status({ isUnavailable: (_t, id) => id === "c1" }));

    await userEvent.hover(screen.getAllByRole("button", { name: "출처 1, 확인 불가" })[0]);
    expect(screen.queryByTestId("citation-preview")).toBeNull();
  });

  it("works without a provider: nothing is active or unavailable", () => {
    render(<AnswerView result={RESULT} turnId="t1" onOpenCitation={() => undefined} />);
    expect(screen.getByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }).getAttribute("aria-pressed")).toBe("false");
  });
});
