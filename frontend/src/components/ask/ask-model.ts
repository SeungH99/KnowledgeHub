import { ApiError, NetworkError } from "@/lib/api/client";
import type { ConversationDetail, QueryRequest, QueryResult, StageKey } from "@/lib/api/queries";

// 질의 화면(KH-S03)의 화면 모델. 서버 모양(대화 열기 응답, 스트림 이벤트, 오류)을 화면이 그리는 모양으로 옮긴다. 화면 코드에 서버 규칙이 새지 않게 한 곳에 둔다.

/** 질문 길이 상한(API 명세서 4.1절 구현 2항: 앞뒤 공백을 뺀 1~500자). 서버가 같은 값을 400으로 거절한다. */
export const QUESTION_MAX = 500;

export const STAGES: readonly StageKey[] = ["searching", "generating", "verifying"];
export type StageState = "waiting" | "current" | "done";

/** 질문 하나에 붙은 범위. unknown은 지운·숨은 폴더라 이름도 ID도 없다("범위를 지정한 질문", DR42). */
export type ScopeView = { kind: "none" } | { kind: "folder"; folderId: string; name: string } | { kind: "unknown" };

/** 실패 종류(DR10 오류 표). 화면이 종류마다 문구와 행동을 고른다. */
export type QueryFailure =
  | "search" // 검색 실패, 서버 오류 -> [다시 시도]
  | "network" // 연결 끊김, 종료 이벤트 없이 끝남 -> [대화 다시 불러오기]
  | "in_progress" // 429 GENERATION_IN_PROGRESS
  | "app_limit" // 429 APP_RATE_LIMITED
  | "rejected" // 403 CSRF_FAILED 등, 400
  | "conversation_missing" // 404
  | "session"; // 401(제자리 로그인 대화상자)

export type TurnBody =
  | { kind: "generating"; stage: StageKey | null }
  /** 다시 연 대화에서 서버가 아직 처리 중인 턴("작성 중", D12). */
  | { kind: "working" }
  /** live는 방금 스트림으로 받은 결과(검색 경로와 판정 시각을 알고 있다). */
  | { kind: "done"; result: QueryResult; live: boolean }
  /** 다시 열 때 재판정에서 가려진 답(DR1-2). 본문과 인용이 없다. */
  | { kind: "hidden" }
  /** 서버가 처리 실패로 저장한 턴(D12). */
  | { kind: "failed" }
  | { kind: "error"; failure: QueryFailure };

export type AskTurn = {
  /** 화면 안 키. 보내는 중에는 로컬 키, 서버가 턴을 알린 뒤나 다시 연 턴은 서버 턴 ID. */
  key: string;
  turnId: string | null;
  question: string;
  scope: ScopeView;
  /** [다시 시도]와 [범위 넓혀 다시 묻기]가 같은 질문을 다시 보내는 데 쓴다. */
  resend: Pick<QueryRequest, "question" | "seedQuestionId">;
  /** 이 질문의 범위 폴더(지금 보이는 폴더일 때만 안다). [다시 시도]가 같은 범위로 다시 보낸다. */
  scopeFolderId: string | null;
  body: TurnBody;
};

export function turnsFromConversation(detail: ConversationDetail): AskTurn[] {
  return detail.turns.map((turn) => {
    let body: TurnBody;
    if (turn.hidden) body = { kind: "hidden" };
    else if (turn.status === "pending") body = { kind: "working" };
    else if (turn.status === "failed" || !turn.result) body = { kind: "failed" };
    else body = { kind: "done", result: turn.result, live: false };
    let scope: ScopeView = { kind: "none" };
    if (turn.scope) scope = turn.scope.folder_id && turn.scope.name ? { kind: "folder", folderId: turn.scope.folder_id, name: turn.scope.name } : { kind: "unknown" };
    return { key: turn.id, turnId: turn.id, question: turn.question, scope, resend: { question: turn.question }, scopeFolderId: turn.scope?.folder_id ?? null, body };
  });
}

/** 답 안 번호 표식(DR2): 답마다 1부터, 블록에 처음 나온 순서, 같은 citation.id는 같은 번호. 블록이 쓰지 않은 인용은 뒤에 붙는다. */
export function citationNumbers(result: QueryResult): Record<string, number> {
  const numbers: Record<string, number> = {};
  const known = new Set(result.citations.map((citation) => citation.id));
  const add = (id: string) => {
    if (known.has(id) && !(id in numbers)) numbers[id] = Object.keys(numbers).length + 1;
  };
  for (const block of result.answer?.blocks ?? []) block.citation_ids.forEach(add);
  for (const citation of result.citations) add(citation.id);
  return numbers;
}

export const sourceCount = (result: QueryResult): number => result.citations.length;

export function stageStates(current: StageKey | null): Record<StageKey, StageState> {
  const at = current ? STAGES.indexOf(current) : -1;
  return Object.fromEntries(STAGES.map((stage, index) => [stage, index < at ? "done" : index === at ? "current" : "waiting"])) as Record<StageKey, StageState>;
}

/** 단계는 앞으로만 간다. 모르는 단계 이름은 무시한다. */
export function advanceStage(current: StageKey | null, next: string): StageKey | null {
  const to = STAGES.indexOf(next as StageKey);
  if (to === -1) return current;
  return current && STAGES.indexOf(current) >= to ? current : (next as StageKey);
}

export type BandGroup = "transient" | "limit" | "verification";

const TRANSIENT = new Set(["PROVIDER_RATE_LIMITED", "PROVIDER_TIMEOUT", "PROVIDER_ERROR"]);
const LIMIT = new Set(["SESSION_QUOTA_REACHED", "DAILY_SPEND_CAP_REACHED", "GENERATION_DISABLED", "PROVIDER_NOT_CONFIGURED"]);

/** evidence_only 사유 묶음(DR5). 모르는 사유는 재시도를 내놓지 않는 검증 실패 묶음으로 본다. */
export function bandGroup(reason: string): BandGroup {
  if (TRANSIENT.has(reason)) return "transient";
  if (LIMIT.has(reason)) return "limit";
  return "verification";
}

/** 질의 요청이 무엇을 실었는가. 서버는 없는 대화와 없는 예시 질문 둘 다 404 NOT_FOUND로 답한다. */
export type SentRefs = { conversation: boolean; seed: boolean };

export function failureOfError(error: unknown, sent: SentRefs = { conversation: false, seed: false }): QueryFailure {
  if (error instanceof NetworkError) return "network";
  if (!(error instanceof ApiError)) return "search";
  if (error.status === 401) return "session";
  // 대화를 실었을 때만 대화가 사라진 것이다. 대화 없이 온 404는 없는 예시 질문이라 화면은 그대로 두고 요청 실패로 알린다.
  // 둘을 같이 실었으면 본문으로 가를 수 없어 conversation_missing으로 돌려주고 부르는 쪽이 대화를 열어 확인한다.
  if (error.status === 404) return sent.conversation ? "conversation_missing" : "rejected";
  if (error.status === 429) return error.problem.reason === "GENERATION_IN_PROGRESS" ? "in_progress" : "app_limit";
  if (error.status === 400 || error.status === 403) return "rejected";
  return "search";
}

/** 스트림이 시작된 뒤 온 error 이벤트. 검색 실패만 다시 시도를 준다. 그 밖(처리 예외, 마감 초과)은 서버가 턴을 끝까지 저장하므로 대화를 다시 불러온다. */
export function failureOfEvent(code: string): QueryFailure {
  return code === "SEARCH_UNAVAILABLE" ? "search" : "network";
}

export type QuestionProblem = { kind: "empty" } | { kind: "too_long"; max: number; length: number };

/** 보내기 전 검사(빈 입력, 길이 초과). 앞뒤 공백을 뺀 뒤 글자(코드 포인트) 수로 센다. 서버도 같은 규칙으로 400을 낸다. */
export function questionProblem(text: string): QuestionProblem | null {
  const length = [...text.trim()].length;
  if (length === 0) return { kind: "empty" };
  if (length > QUESTION_MAX) return { kind: "too_long", max: QUESTION_MAX, length };
  return null;
}
