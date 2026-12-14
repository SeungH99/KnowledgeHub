import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CitationItem, QueryResult } from "@/lib/api/queries";
import type { AskTurn } from "./ask-model";
import { AnswerView, EvidenceExcerpts } from "./answer-view";
import { EvidenceBand, FailureBand, NoteBand, WithheldBand } from "./result-bands";
import { StageIndicator } from "./stage-indicator";
import { TurnView } from "./turn-view";

const citation = (id: string, title: string, label: string, text = "근거 문단"): CitationItem => ({
  id,
  chunk_id: `k-${id}`,
  document: { id: `d-${id}`, title },
  version: { id: `v-${id}`, version_no: 1 },
  locator: {},
  location_label: label,
  paragraphs: [{ block_index: 0, text }],
  file_url: `/f/${id}`,
});
const C1 = citation("c1", "구매 승인 절차", "2쪽", "제3조(사전 승인) 모든 발주는 발주서 발송 전에 승인을 받는다.");
const C2 = citation("c2", "견적 비교 양식 안내", "시트 Sheet1, A26:F50");

const answered = (over: Partial<QueryResult> = {}): QueryResult => ({
  query_id: "q",
  status: "answered",
  reason: "GENERATED",
  message: null,
  answer: { blocks: [{ text: "발주 전에 팀장 승인이 필요합니다.", citation_ids: ["c1", "c2"] }, { text: "견적 비교표를 붙입니다.", citation_ids: ["c2"] }] },
  citations: [C1, C2],
  evidence: [],
  retrieval_path: "hybrid",
  decided_at: "2026-12-12T09:30:00Z",
  ...over,
});

const turn = (over: Partial<AskTurn> = {}): AskTurn => ({
  key: "t1",
  turnId: "t1",
  question: "발주 전에 어떤 승인이 필요한가요?",
  scope: { kind: "none" },
  resend: { question: "발주 전에 어떤 승인이 필요한가요?" },
  scopeFolderId: null,
  body: { kind: "done", result: answered(), live: true },
  ...over,
});

describe("StageIndicator (DR6)", () => {
  it("lists the three real stages with a hidden word for each state", () => {
    render(<StageIndicator stage="generating" />);

    const list = screen.getByRole("list", { name: "진행 단계" });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual(["근거 검색완료", "답변 작성진행 중", "인용 확인대기"]);
    expect(items[1].getAttribute("aria-current")).toBe("step");
  });

  it("shows only waiting stages before the server reports the first one, and a skeleton the screen reader skips", () => {
    const { container } = render(<StageIndicator stage={null} />);

    expect(screen.getAllByText("대기")).toHaveLength(3);
    expect(container.querySelectorAll("[aria-hidden='true']").length).toBeGreaterThan(0);
  });

  it("is not a live region itself (the screen's status area announces changes)", () => {
    render(<StageIndicator stage="searching" />);

    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("result bands (DR5, DR26)", () => {
  it("evidence_only transient: first line, second line and a retry button", async () => {
    const onRetry = vi.fn();
    render(<EvidenceBand reason="PROVIDER_TIMEOUT" onRetry={onRetry} />);

    expect(screen.getByText("답변을 만들지 못해 관련 원문만 보여드립니다")).toBeTruthy();
    expect(screen.getByText("답변 생성이 잠시 원활하지 않습니다. 잠시 뒤 다시 시도해 주세요.")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["DAILY_SPEND_CAP_REACHED", "지금은 답변을 새로 만들 수 없습니다. 아래 원문으로 확인해 주세요."],
    ["CITATION_CHECK_FAILED", "모든 문장을 원문으로 확인하지 못해 답변을 보여드리지 않습니다. 아래 원문으로 확인해 주세요."],
  ])("evidence_only %s has no retry button and says %s", (reason, line) => {
    render(<EvidenceBand reason={reason} onRetry={() => undefined} />);

    expect(screen.getByText(line)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("never uses the word 권한 in the verification band (PERMISSION_CHANGED lives there)", () => {
    render(<EvidenceBand reason="PERMISSION_CHANGED" />);

    expect(document.body.textContent).not.toContain("권한");
  });

  it("withheld: fixed sentence and 질문 바꾸기 · 예시 질문, no widen button without a scope", () => {
    render(<WithheldBand seeds={[]} onSeed={() => undefined} />);

    expect(screen.getByText("현재 접근 가능한 자료에서 답변의 근거를 확인하지 못했습니다")).toBeTruthy();
    expect(screen.getByText("질문 바꾸기 · 예시 질문")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "범위 넓혀 다시 묻기" })).toBeNull();
  });

  it("withheld in a scope adds the secondary [범위 넓혀 다시 묻기] and puts the example questions under the band", async () => {
    const onWiden = vi.fn();
    const onSeed = vi.fn();
    render(<WithheldBand seeds={[{ id: "s1", text: "출장비 정산에 필요한 증빙은 무엇인가요?" }]} onSeed={onSeed} onWiden={onWiden} />);

    await userEvent.click(screen.getByRole("button", { name: "범위 넓혀 다시 묻기" }));
    expect(onWiden).toHaveBeenCalledTimes(1);
    const group = screen.getByRole("group", { name: "예시 질문" });
    await userEvent.click(within(group).getByRole("button", { name: "출장비 정산에 필요한 증빙은 무엇인가요?" }));
    expect(onSeed).toHaveBeenCalledWith({ id: "s1", text: "출장비 정산에 필요한 증빙은 무엇인가요?" });
  });

  it("lets a long example question wrap (no nowrap overflow at 320px)", () => {
    render(<WithheldBand seeds={[{ id: "s1", text: "매우 긴 예시 질문입니다" }]} onSeed={() => undefined} />);

    const button = within(screen.getByRole("group", { name: "예시 질문" })).getByRole("button");
    expect(button.className).toContain("whitespace-normal");
    expect(button.className).toContain("h-auto");
  });

  it.each([
    ["search", "근거를 찾다가 문제가 생겼습니다.", "질문은 그대로 있습니다. 다시 시도해 주세요."],
    ["in_progress", "이전 질문의 답변을 만드는 중입니다.", "그 답변이 끝난 뒤 다시 질문해 주세요."],
    ["app_limit", "지금은 질문을 받을 수 없습니다.", "잠시 뒤 다시 질문해 주세요."],
    ["rejected", "요청을 처리하지 못했습니다.", "화면을 새로고침한 뒤 다시 시도해 주세요."],
  ] as const)("request failure %s shows its confirmed title and line", (failure, title, body) => {
    render(<FailureBand failure={failure} />);

    expect(screen.getByText(title)).toBeTruthy();
    expect(screen.getByText(body)).toBeTruthy();
  });

  it("offers 다시 시도 only for a search failure, and none for 429 states", () => {
    const { rerender } = render(<FailureBand failure="search" onRetry={() => undefined} />);
    expect(screen.getByRole("button", { name: "다시 시도" })).toBeTruthy();
    rerender(<FailureBand failure="in_progress" onRetry={() => undefined} />);
    expect(screen.queryByRole("button")).toBeNull();
    rerender(<FailureBand failure="app_limit" onRetry={() => undefined} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("network failure offers [대화 다시 불러오기] and never [다시 시도] (a resend would duplicate the question)", async () => {
    const onReload = vi.fn();
    render(<FailureBand failure="network" onReload={onReload} onRetry={() => undefined} />);

    expect(screen.queryByRole("button", { name: "다시 시도" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "대화 다시 불러오기" }));
    expect(onReload).toHaveBeenCalledTimes(1);
  });

  it("network failure with no conversation to reload keeps the title once and only adds the short retry line (no repeated sentence)", async () => {
    const onRetry = vi.fn();
    const { container } = render(<FailureBand failure="network" onRetry={onRetry} />);

    expect(screen.getAllByText("서버와 연결이 끊겼습니다.")).toHaveLength(1);
    expect(screen.getByText("다시 시도해 주세요.")).toBeTruthy();
    expect(container.textContent).not.toContain("서버와 연결이 끊겼습니다. 다시 시도해 주세요.");
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("notes for a turn still being written, a failed turn and a masked answer carry no action", () => {
    const { rerender } = render(<NoteBand kind="working" />);
    expect(screen.getByText("작성 중")).toBeTruthy();
    rerender(<NoteBand kind="failed" />);
    expect(screen.getByText("답변을 만들지 못했습니다")).toBeTruthy();
    rerender(<NoteBand kind="hidden" />);
    expect(screen.getByText("이 답변은 지금 확인할 수 없습니다")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("AnswerView (DR2, DR16, DR19)", () => {
  it("renders each block as plain text (no bubble) with a numbered marker for every citation, in order", () => {
    render(<AnswerView result={answered()} onOpenCitation={() => undefined} />);

    expect(screen.getByText("발주 전에 팀장 승인이 필요합니다.")).toBeTruthy();
    const markers = screen.getAllByRole("button", { name: /^출처 \d, / }).filter((button) => button.closest("p"));
    expect(markers.map((marker) => marker.getAttribute("aria-label"))).toEqual([
      "출처 1, 구매 승인 절차 2쪽",
      "출처 2, 견적 비교 양식 안내 시트 Sheet1, A26:F50",
      "출처 2, 견적 비교 양식 안내 시트 Sheet1, A26:F50",
    ]);
  });

  it("keeps a sentence the model split at a citation in one paragraph, with the connector blocks between the parts", () => {
    const split = answered({
      answer: {
        blocks: [
          { text: "50만 원 미만은 팀장이 승인하고,", citation_ids: ["c1"] },
          { text: " ", citation_ids: [] },
          { text: "500만 원을 넘으면 본부장이 승인합니다.", citation_ids: ["c2"] },
          { text: "입니다. 다만", citation_ids: [] },
        ],
      },
    });
    render(<AnswerView result={split} onOpenCitation={() => undefined} />);

    const paragraph = screen.getByText("50만 원 미만은 팀장이 승인하고,").closest("p");
    expect(paragraph).toBe(screen.getByText("500만 원을 넘으면 본부장이 승인합니다.").closest("p"));
    expect(paragraph).toBe(screen.getByText("입니다. 다만").closest("p"));
    expect(paragraph?.className).toContain("whitespace-pre-wrap");
    expect(paragraph?.textContent).toContain("승인하고,");
    expect(within(paragraph as HTMLElement).getAllByRole("button")).toHaveLength(2);
  });

  it("breaks the paragraph only where the model wrote a blank line (a connector block with \\n\\n)", () => {
    const broken = answered({
      answer: { blocks: [{ text: "첫 문단입니다.", citation_ids: ["c1"] }, { text: "\n\n", citation_ids: [] }, { text: "둘째 문단입니다.", citation_ids: ["c2"] }] },
    });
    render(<AnswerView result={broken} onOpenCitation={() => undefined} />);

    const paragraph = screen.getByText("첫 문단입니다.").closest("p");
    expect(paragraph).toBe(screen.getByText("둘째 문단입니다.").closest("p"));
    expect(paragraph?.textContent).toMatch(/첫 문단입니다\.[\s\S]*\n\n[\s\S]*둘째 문단입니다\./);
    expect(paragraph?.className).toContain("whitespace-pre-wrap");
  });

  it("gives the same citation id the same number", () => {
    render(<AnswerView result={answered()} onOpenCitation={() => undefined} />);

    const text = screen.getAllByRole("button", { name: "출처 2, 견적 비교 양식 안내 시트 Sheet1, A26:F50" }).map((button) => button.textContent);
    expect(text).toEqual(["2", "2"]);
  });

  it("lists 출처 n개 with document, version and location line, each a 44px focusable control", () => {
    render(<AnswerView result={answered()} onOpenCitation={() => undefined} />);

    const list = screen.getByRole("region", { name: "출처 2개" });
    const items = within(list).getAllByRole("button");
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain("구매 승인 절차");
    expect(items[0].textContent).toContain("v1 · 2쪽");
    expect(items[1].textContent).toContain("v1 · 시트 Sheet1, A26:F50");
    expect(items[0].className).toContain("min-h-touch-target");
  });

  it("calls the single extension point with the citation and its number when a marker or a source item is pressed", async () => {
    const onOpenCitation = vi.fn();
    render(<AnswerView result={answered()} onOpenCitation={onOpenCitation} />);

    await userEvent.click(screen.getAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" })[0]);
    expect(onOpenCitation).toHaveBeenLastCalledWith(expect.objectContaining({ citation: C1, number: 1 }));
    await userEvent.click(within(screen.getByRole("region", { name: "출처 2개" })).getAllByRole("button")[1]);
    expect(onOpenCitation).toHaveBeenLastCalledWith(expect.objectContaining({ citation: C2, number: 2 }));
  });

  it("shows the verification line, and the 이 답변에 대해 fold with path and time only for a fresh result", async () => {
    const { rerender } = render(<AnswerView result={answered()} live onOpenCitation={() => undefined} />);

    expect(screen.getByText("모든 문장을 원문 인용으로 확인했습니다")).toBeTruthy();
    const fold = screen.getByRole("button", { name: "이 답변에 대해" });
    expect(fold.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByText("검색 경로 하이브리드")).toBeNull();
    await userEvent.click(fold);
    expect(fold.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("검색 경로 하이브리드")).toBeTruthy();
    expect(screen.getByText(/판정 시각/)).toBeTruthy();

    rerender(<AnswerView result={answered({ retrieval_path: undefined, decided_at: undefined })} onOpenCitation={() => undefined} />);
    expect(screen.queryByRole("button", { name: "이 답변에 대해" })).toBeNull();
    expect(screen.getByText("모든 문장을 원문 인용으로 확인했습니다")).toBeTruthy();
  });

  it("shows a preview (document, version, location, start of the paragraph) on keyboard focus and hides it on Escape", async () => {
    render(<AnswerView result={answered()} onOpenCitation={() => undefined} />);

    await userEvent.tab();
    const marker = screen.getAllByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" })[0];
    expect(document.activeElement).toBe(marker);
    expect(screen.getByText(/제3조\(사전 승인\)/)).toBeTruthy();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText(/제3조\(사전 승인\)/)).toBeNull();
  });
});

describe("EvidenceExcerpts (evidence_only)", () => {
  it("lists document, version, location and the passage, without sentence-like answer text", () => {
    render(<EvidenceExcerpts items={[C1, C2]} />);

    const list = screen.getByRole("list", { name: "관련 원문" });
    const items = within(list).getAllByRole("listitem");
    expect(items[0].textContent).toContain("구매 승인 절차");
    expect(items[0].textContent).toContain("v1 · 2쪽");
    expect(items[0].textContent).toContain("제3조(사전 승인)");
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });
});

describe("TurnView (DR19, DR42)", () => {
  const handlers = { seeds: [], onSeed: () => undefined, onOpenCitation: () => undefined, onRetry: () => undefined, onReload: () => undefined, onWiden: () => undefined, canReload: true };

  it("puts the question in a right-aligned bubble and the answer next to it as an article named by that question", () => {
    render(<TurnView turn={turn()} {...handlers} />);

    const bubble = screen.getByRole("heading", { name: "발주 전에 어떤 승인이 필요한가요?" });
    expect(bubble.className).toContain("self-end");
    expect(screen.getByRole("article", { name: "발주 전에 어떤 승인이 필요한가요?" })).toBeTruthy();
  });

  it("shows the scope line 12px text-muted when the turn had a visible scope", () => {
    render(<TurnView turn={turn({ scope: { kind: "folder", folderId: "f1", name: "구매 규정" } })} {...handlers} />);

    const line = screen.getByText("구매 규정에서 찾음");
    expect(line.className).toContain("text-text-muted");
    expect(line.className).toContain("text-[12px]");
  });

  it("says 범위를 지정한 질문 for an unknown scope and shows no folder name or id", () => {
    const { container } = render(<TurnView turn={turn({ scope: { kind: "unknown" } })} {...handlers} />);

    expect(screen.getByText("범위를 지정한 질문")).toBeTruthy();
    expect(container.textContent).not.toMatch(/에서 찾음/);
    expect(container.innerHTML).not.toContain("folder");
  });

  it("has no scope line when the turn asked about everything", () => {
    const { container } = render(<TurnView turn={turn()} {...handlers} />);

    expect(container.textContent).not.toContain("에서 찾음");
    expect(container.textContent).not.toContain("범위를 지정한 질문");
  });

  it("shows the stage list and skeleton for a turn being generated", () => {
    render(<TurnView turn={turn({ body: { kind: "generating", stage: "searching" } })} {...handlers} />);

    expect(screen.getByRole("list", { name: "진행 단계" })).toBeTruthy();
  });

  it("masks a hidden answer: only the question and the sentence, no body and no sources", () => {
    const { container } = render(<TurnView turn={turn({ body: { kind: "hidden" } })} {...handlers} />);

    expect(screen.getByText("이 답변은 지금 확인할 수 없습니다")).toBeTruthy();
    expect(container.textContent).not.toContain("구매 승인 절차");
    expect(screen.queryByRole("region", { name: /출처/ })).toBeNull();
  });

  it("shows 작성 중 for a pending turn and 답변을 만들지 못했습니다 for a failed turn", () => {
    const { rerender } = render(<TurnView turn={turn({ body: { kind: "working" } })} {...handlers} />);
    expect(screen.getByText("작성 중")).toBeTruthy();
    rerender(<TurnView turn={turn({ body: { kind: "failed" } })} {...handlers} />);
    expect(screen.getByText("답변을 만들지 못했습니다")).toBeTruthy();
  });

  it("evidence_only shows the band and the excerpts, with a retry only for the transient group", async () => {
    const onRetry = vi.fn();
    const result: QueryResult = { query_id: "q", status: "evidence_only", reason: "PROVIDER_ERROR", message: "x", answer: null, citations: [], evidence: [C1], retrieval_path: "hybrid", decided_at: "2026-12-12T09:30:00Z" };
    render(<TurnView turn={turn({ body: { kind: "done", result, live: true } })} {...handlers} onRetry={onRetry} />);

    expect(screen.getByText("답변을 만들지 못해 관련 원문만 보여드립니다")).toBeTruthy();
    expect(screen.getByRole("list", { name: "관련 원문" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(onRetry).toHaveBeenCalledWith(expect.objectContaining({ key: "t1" }));
  });

  it("withheld in a scope offers the widen action for a turn that had a scope, and none otherwise", async () => {
    const onWiden = vi.fn();
    const result: QueryResult = { query_id: "q", status: "withheld", reason: "NO_ALLOWED_EVIDENCE", message: "고정", answer: null, citations: [], evidence: [] };
    const { rerender } = render(
      <TurnView turn={turn({ scope: { kind: "folder", folderId: "f1", name: "경비" }, body: { kind: "done", result, live: true } })} {...handlers} onWiden={onWiden} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "범위 넓혀 다시 묻기" }));
    expect(onWiden).toHaveBeenCalledWith(expect.objectContaining({ key: "t1" }));

    rerender(<TurnView turn={turn({ body: { kind: "done", result, live: true } })} {...handlers} onWiden={onWiden} />);
    expect(screen.queryByRole("button", { name: "범위 넓혀 다시 묻기" })).toBeNull();
  });

  it("offers the widen action also for a reopened turn whose scope folder is no longer visible", () => {
    const result: QueryResult = { query_id: "q", status: "withheld", reason: "NO_ALLOWED_EVIDENCE", message: "고정", answer: null, citations: [], evidence: [] };
    render(<TurnView turn={turn({ scope: { kind: "unknown" }, body: { kind: "done", result, live: false } })} {...handlers} />);

    expect(screen.getByRole("button", { name: "범위 넓혀 다시 묻기" })).toBeTruthy();
  });
});
