import { NetworkError, apiRequest, apiStream } from "./client";
import { createSseParser } from "./sse";

// 질의 API(API 명세서 4절, 4.1절): 질문(fetch POST, SSE 응답), 시드 질문, 대화 열기·삭제. 목록은 auth.ts의 fetchConversations다.

export type AnswerBlock = { text: string; citation_ids: string[] };

/** 인용 한 건(`citations[]`)과 근거 발췌 한 건(`evidence[]`)이 같은 모양이다. */
export type CitationItem = {
  id: string;
  chunk_id: string;
  document: { id: string; title: string };
  version: { id: string; version_no: number };
  locator: Record<string, unknown>;
  /** 형식별 위치 한 줄("2쪽", "시트 Sheet1, A26:F50", "슬라이드 3", "14~15줄", 절 제목). */
  location_label: string;
  paragraphs: { block_index: number; text: string }[];
  file_url: string;
};

export type QueryStatus = "answered" | "evidence_only" | "withheld";

/** 질의 결과. 다시 연 대화의 `turns[].result`에는 `retrieval_path`와 `decided_at`이 없다. */
export type QueryResult = {
  query_id: string | null;
  status: QueryStatus;
  reason: string;
  message: string | null;
  answer: { blocks: AnswerBlock[] } | null;
  citations: CitationItem[];
  evidence: CitationItem[];
  retrieval_path?: string;
  decided_at?: string;
};

export type TurnStatus = "pending" | "done" | "failed";
/** 질문별 범위. `folder_id`가 null이면 지운·숨은 폴더라 이름도 ID도 없다("범위를 지정한 질문"). */
export type TurnScope = { folder_id: string | null; name: string | null };
export type ConversationTurn = {
  id: string;
  position: number;
  status: TurnStatus;
  question: string;
  scope: TurnScope | null;
  hidden: boolean;
  result: QueryResult | null;
};
export type ConversationDetail = { id: string; title: string; updated_at: string; turns: ConversationTurn[] };
export type SeedQuestion = { id: string; text: string };

export type StageKey = "searching" | "generating" | "verifying";

/** 질의 스트림 이벤트. 첫 `turn`이 대화·턴 ID를 알리고, 마지막에 `result` 또는 `error` 하나가 온다. */
export type QueryEvent =
  | { type: "turn"; conversationId: string; turnId: string }
  | { type: "stage"; stage: string; label: string }
  | { type: "result"; result: QueryResult }
  | { type: "error"; code: string; requestId: string | null; title: string; detail: string };

export type QueryRequest = {
  /** 질문 글자. `seedQuestionId`와 둘 중 하나. */
  question?: string;
  seedQuestionId?: string;
  conversationId?: string | null;
  scopeFolderId?: string | null;
};

const orgPath = (orgId: string) => `/organizations/${orgId}`;

function requestBody(request: QueryRequest): Record<string, string> {
  const body: Record<string, string> = {};
  if (request.seedQuestionId) body.seed_question_id = request.seedQuestionId;
  else if (request.question !== undefined) body.question = request.question;
  if (request.conversationId) body.conversation_id = request.conversationId;
  if (request.scopeFolderId) body.scope_folder_id = request.scopeFolderId;
  return body;
}

function asString(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function toEvent(name: string, data: string): QueryEvent | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(data);
  } catch {
    return null; // JSON이 아닌 이벤트는 건너뛴다. 종료 이벤트가 없으면 호출한 쪽이 "끝났지만 결과 없음"으로 본다.
  }
  if (!parsed || typeof parsed !== "object") return null;
  const body = parsed as Record<string, unknown>;
  if (name === "turn") return { type: "turn", conversationId: asString(body.conversation_id), turnId: asString(body.turn_id) };
  if (name === "stage") return { type: "stage", stage: asString(body.stage), label: asString(body.label) };
  if (name === "result") return { type: "result", result: body as unknown as QueryResult };
  if (name === "error") {
    return { type: "error", code: asString(body.code), requestId: typeof body.request_id === "string" ? body.request_id : null, title: asString(body.title), detail: asString(body.detail) };
  }
  return null;
}

export type StreamOutcome = { terminal: boolean };

/**
 * 질문을 보내고 응답 스트림을 끝까지(종료 이벤트나 연결 끝까지) 읽는다. 이벤트는 오는 대로 onEvent로 넘긴다.
 * - 스트림 전 거절(401, 400, 404, 429 ...)은 ApiError, 닿지 못하거나 스트림 도중 끊기면 NetworkError, 중단하면 AbortError를 올린다.
 * - 종료 이벤트(result, error) 없이 연결이 끝나면 `{terminal: false}`로 돌아온다.
 * 401은 화면이 제자리 로그인 대화상자로 다루므로 세션 만료 알림(로그인 화면 이동)을 내지 않는다.
 */
export async function streamQuery(orgId: string, request: QueryRequest, options: { signal?: AbortSignal; onEvent: (event: QueryEvent) => void }): Promise<StreamOutcome> {
  const response = await apiStream(`${orgPath(orgId)}/queries/`, { body: requestBody(request), signal: options.signal, expectUnauthorized: true });
  if (!response.body) return { terminal: false };

  const reader = response.body.getReader();
  let terminal = false;
  const parser = createSseParser((raw) => {
    if (terminal) return;
    const event = toEvent(raw.event, raw.data);
    if (!event) return;
    options.onEvent(event);
    if (event.type === "result" || event.type === "error") terminal = true;
  });
  const onAbort = () => void reader.cancel().catch(() => undefined);
  options.signal?.addEventListener("abort", onAbort, { once: true });
  try {
    while (!terminal) {
      let step: ReadableStreamReadResult<Uint8Array>;
      try {
        step = await reader.read();
      } catch {
        if (options.signal?.aborted) throw new DOMException("Aborted", "AbortError");
        throw new NetworkError();
      }
      if (options.signal?.aborted) throw new DOMException("Aborted", "AbortError");
      if (step.done) break;
      parser.push(step.value);
    }
    parser.finish();
    return { terminal };
  } finally {
    options.signal?.removeEventListener("abort", onAbort);
    if (terminal) void reader.cancel().catch(() => undefined);
  }
}

export async function fetchSeedQuestions(orgId: string, signal?: AbortSignal): Promise<SeedQuestion[]> {
  const body = await apiRequest<{ results: SeedQuestion[] }>(`${orgPath(orgId)}/seed-questions/`, { signal });
  return body.results;
}

export function fetchConversation(orgId: string, conversationId: string, signal?: AbortSignal): Promise<ConversationDetail> {
  return apiRequest<ConversationDetail>(`${orgPath(orgId)}/conversations/${conversationId}/`, { signal });
}

export function deleteConversation(orgId: string, conversationId: string): Promise<void> {
  return apiRequest<void>(`${orgPath(orgId)}/conversations/${conversationId}/`, { method: "DELETE" });
}
