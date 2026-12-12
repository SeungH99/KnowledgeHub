import { describe, expect, it } from "vitest";
import { ApiError, NetworkError } from "@/lib/api/client";
import type { ConversationDetail, QueryResult } from "@/lib/api/queries";
import { QUESTION_MAX, advanceStage, bandGroup, citationNumbers, failureOfError, failureOfEvent, questionProblem, sourceCount, stageStates, turnsFromConversation } from "./ask-model";

const ANSWERED: QueryResult = {
  query_id: "q1",
  status: "answered",
  reason: "GENERATED",
  message: null,
  answer: { blocks: [{ text: "첫 문장", citation_ids: ["c2", "c1"] }, { text: "둘째 문장", citation_ids: ["c1"] }] },
  citations: [
    { id: "c1", chunk_id: "k1", document: { id: "d1", title: "구매 승인 절차" }, version: { id: "v1", version_no: 1 }, locator: {}, location_label: "2쪽", paragraphs: [], file_url: "/f1" },
    { id: "c2", chunk_id: "k2", document: { id: "d2", title: "견적 비교 양식 안내" }, version: { id: "v2", version_no: 1 }, locator: {}, location_label: "시트 Sheet1, A26:F50", paragraphs: [], file_url: "/f2" },
  ],
  evidence: [],
};

const detail = (turns: Partial<ConversationDetail["turns"][number]>[]): ConversationDetail => ({
  id: "c1",
  title: "t",
  updated_at: "x",
  turns: turns.map((turn, index) => ({ id: `t${index}`, position: index, status: "done", question: `질문 ${index}`, scope: null, hidden: false, result: ANSWERED, ...turn })),
});

describe("turnsFromConversation (대화 다시 열기, DR1-2, DR42)", () => {
  it("keeps the questions in order and uses the server turn id as the key", () => {
    const turns = turnsFromConversation(detail([{}, {}]));

    expect(turns.map((turn) => [turn.key, turn.turnId, turn.question])).toEqual([
      ["t0", "t0", "질문 0"],
      ["t1", "t1", "질문 1"],
    ]);
  });

  it("shows a done turn with its result", () => {
    expect(turnsFromConversation(detail([{}]))[0].body).toEqual({ kind: "done", result: ANSWERED, live: false });
  });

  it("masks a hidden answer: no result, no citations, only the question", () => {
    const [turn] = turnsFromConversation(detail([{ hidden: true, result: null }]));

    expect(turn.body).toEqual({ kind: "hidden" });
    expect(JSON.stringify(turn)).not.toContain("구매 승인 절차");
  });

  it("shows a pending turn as 작성 중 and a failed turn as failed, without a result", () => {
    const turns = turnsFromConversation(detail([{ status: "pending", result: null }, { status: "failed", result: null }]));

    expect(turns.map((turn) => turn.body.kind)).toEqual(["working", "failed"]);
  });

  it("gives a visible scope folder its current name", () => {
    const [turn] = turnsFromConversation(detail([{ scope: { folder_id: "f1", name: "구매 규정" } }]));

    expect(turn.scope).toEqual({ kind: "folder", folderId: "f1", name: "구매 규정" });
  });

  it("marks a scope with no folder id as unknown and never carries an id or a name", () => {
    const [turn] = turnsFromConversation(detail([{ scope: { folder_id: null, name: null } }]));

    expect(turn.scope).toEqual({ kind: "unknown" });
  });

  it("has no scope for a turn that asked about everything", () => {
    expect(turnsFromConversation(detail([{ scope: null }]))[0].scope).toEqual({ kind: "none" });
  });
});

describe("citation numbers (DR2)", () => {
  it("numbers citations from 1 in the order they first appear in the answer, and the same id keeps its number", () => {
    expect(citationNumbers(ANSWERED)).toEqual({ c2: 1, c1: 2 });
  });

  it("counts every citation in the source list", () => {
    expect(sourceCount(ANSWERED)).toBe(2);
  });

  it("numbers a citation that no block uses after the used ones", () => {
    const extra = { ...ANSWERED, citations: [...ANSWERED.citations, { ...ANSWERED.citations[0], id: "c3" }] };

    expect(citationNumbers(extra)).toEqual({ c2: 1, c1: 2, c3: 3 });
  });
});

describe("stages (DR6)", () => {
  it("starts with every stage waiting", () => {
    expect(stageStates(null)).toEqual({ searching: "waiting", generating: "waiting", verifying: "waiting" });
  });

  it("marks earlier stages done and the current one in progress", () => {
    expect(stageStates("generating")).toEqual({ searching: "done", generating: "current", verifying: "waiting" });
    expect(stageStates("verifying")).toEqual({ searching: "done", generating: "done", verifying: "current" });
  });

  it("never moves back, and ignores a stage it does not know", () => {
    expect(advanceStage("generating", "searching")).toBe("generating");
    expect(advanceStage("searching", "generating")).toBe("generating");
    expect(advanceStage("searching", "mystery")).toBe("searching");
    expect(advanceStage(null, "searching")).toBe("searching");
  });
});

describe("evidence_only reason groups (DR5)", () => {
  it.each([
    ["PROVIDER_RATE_LIMITED", "transient"],
    ["PROVIDER_TIMEOUT", "transient"],
    ["PROVIDER_ERROR", "transient"],
    ["SESSION_QUOTA_REACHED", "limit"],
    ["DAILY_SPEND_CAP_REACHED", "limit"],
    ["GENERATION_DISABLED", "limit"],
    ["PROVIDER_NOT_CONFIGURED", "limit"],
    ["PROVIDER_REFUSED", "verification"],
    ["PROVIDER_TRUNCATED", "verification"],
    ["PROVIDER_EMPTY", "verification"],
    ["PROVIDER_INVALID_REQUEST", "verification"],
    ["CITATION_CHECK_FAILED", "verification"],
    ["PERMISSION_CHANGED", "verification"],
  ])("puts %s in the %s group", (reason, group) => {
    expect(bandGroup(reason)).toBe(group);
  });

  it("falls back to the verification group, which never offers a retry, for a reason it does not know", () => {
    expect(bandGroup("SOMETHING_NEW")).toBe("verification");
  });
});

describe("failures before and during the stream (DR10, DR26)", () => {
  const problem = (status: number, code: string, extra: Record<string, unknown> = {}) => new ApiError(status, { code, ...extra });

  it("reads the 429 reason", () => {
    expect(failureOfError(problem(429, "RATE_LIMITED", { reason: "GENERATION_IN_PROGRESS" }))).toBe("in_progress");
    expect(failureOfError(problem(429, "RATE_LIMITED", { reason: "APP_RATE_LIMITED" }))).toBe("app_limit");
    expect(failureOfError(problem(429, "RATE_LIMITED"))).toBe("app_limit");
  });

  it("maps the other refusals", () => {
    expect(failureOfError(problem(401, "AUTH_REQUIRED"))).toBe("session");
    expect(failureOfError(problem(404, "NOT_FOUND"), { conversation: true, seed: false })).toBe("conversation_missing");
    expect(failureOfError(problem(403, "CSRF_FAILED"))).toBe("rejected");
    expect(failureOfError(problem(403, "ROLE_REQUIRED"))).toBe("rejected");
    expect(failureOfError(problem(400, "INVALID_INPUT"))).toBe("rejected");
    expect(failureOfError(problem(503, "SEARCH_UNAVAILABLE"))).toBe("search");
    expect(failureOfError(problem(500, "INTERNAL_ERROR"))).toBe("search");
  });

  it("reads a 404 by what was sent: the API answers 404 for a missing seed question too, so a seed-only or conversation-less request is a plain refusal", () => {
    expect(failureOfError(problem(404, "NOT_FOUND"), { conversation: false, seed: true })).toBe("rejected");
    expect(failureOfError(problem(404, "NOT_FOUND"), { conversation: false, seed: false })).toBe("rejected");
    // 대화와 시드를 같이 보냈으면 본문으로 가를 수 없다(둘 다 NOT_FOUND). 부르는 쪽이 대화를 다시 열어 본다.
    expect(failureOfError(problem(404, "NOT_FOUND"), { conversation: true, seed: true })).toBe("conversation_missing");
  });

  it("calls a dropped connection a network failure", () => {
    expect(failureOfError(new NetworkError())).toBe("network");
  });

  it("maps the error event codes", () => {
    expect(failureOfEvent("SEARCH_UNAVAILABLE")).toBe("search");
    // 처리 마감 초과나 처리 예외: 서버가 턴을 끝까지 저장하므로 대화를 다시 불러와 본다.
    expect(failureOfEvent("INTERNAL_ERROR")).toBe("network");
    expect(failureOfEvent("ANYTHING_ELSE")).toBe("network");
  });
});

describe("questionProblem (입력 검증, DR10)", () => {
  it("refuses a blank question", () => {
    expect(questionProblem("   \n ")).toEqual({ kind: "empty" });
  });

  it("allows 500 characters after trimming and refuses 501 with the current count", () => {
    expect(questionProblem(` ${"가".repeat(QUESTION_MAX)} `)).toBeNull();
    expect(questionProblem("가".repeat(QUESTION_MAX + 1))).toEqual({ kind: "too_long", max: QUESTION_MAX, length: QUESTION_MAX + 1 });
  });

  it("counts characters, not UTF-16 units", () => {
    expect(questionProblem("😀".repeat(QUESTION_MAX))).toBeNull();
  });
});
