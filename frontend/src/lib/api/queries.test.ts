import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, NetworkError, resetCsrfToken } from "./client";
import { deleteConversation, fetchConversation, fetchSeedQuestions, streamQuery, type QueryEvent } from "./queries";

const encode = (text: string) => new TextEncoder().encode(text);
const sse = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;
const RESULT = { query_id: "q1", status: "answered", reason: "GENERATED", message: null, answer: { blocks: [] }, citations: [], evidence: [], retrieval_path: "hybrid", decided_at: "2026-12-12T09:30:00Z" };

/** 조각을 하나씩 내보내다 마지막에 닫는 응답. 조각 사이에 await가 있어 읽기 루프가 실제로 조각 단위로 돈다. */
function chunked(chunks: Uint8Array[], options: { failAfter?: boolean } = {}): Response {
  let index = 0;
  const body = new ReadableStream<Uint8Array>({
    async pull(controller) {
      await Promise.resolve();
      if (index < chunks.length) controller.enqueue(chunks[index++]);
      else if (options.failAfter) controller.error(new TypeError("network"));
      else controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

let sent: Array<{ url: string; init: RequestInit }>;
let queryAnswer: (init: RequestInit) => Response;

beforeEach(() => {
  resetCsrfToken();
  sent = [];
  queryAnswer = () => chunked([]);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      sent.push({ url, init });
      if (url.endsWith("/auth/csrf/")) return new Response(JSON.stringify({ csrf_token: "t" }));
      return queryAnswer(init);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

async function run(request: Parameters<typeof streamQuery>[1], signal?: AbortSignal) {
  const events: QueryEvent[] = [];
  const outcome = await streamQuery("o1", request, { signal, onEvent: (event) => events.push(event) });
  return { events, outcome };
}

describe("streamQuery", () => {
  it("sends the question with the conversation and scope as ids only, and no history", async () => {
    queryAnswer = () => chunked([encode(sse("turn", { conversation_id: "c1", turn_id: "t1" }))]);

    await run({ question: "그 승인은 누가 하나요?", conversationId: "c1", scopeFolderId: "f1" });

    const body = JSON.parse(sent.find((call) => call.url.endsWith("/queries/"))!.init.body as string);
    expect(body).toEqual({ question: "그 승인은 누가 하나요?", conversation_id: "c1", scope_folder_id: "f1" });
    expect(sent.find((call) => call.url.endsWith("/queries/"))!.url).toBe("/api/v1/organizations/o1/queries/");
  });

  it("sends a seed question by its id instead of text, and leaves out an empty scope and conversation", async () => {
    await run({ seedQuestionId: "s1" });

    expect(JSON.parse(sent.find((call) => call.url.endsWith("/queries/"))!.init.body as string)).toEqual({ seed_question_id: "s1" });
  });

  it("maps turn, stage and result events and reports a terminal event", async () => {
    queryAnswer = () =>
      chunked([
        encode(sse("turn", { conversation_id: "c1", turn_id: "t1" })),
        encode(": heartbeat\n\n"),
        encode(sse("stage", { stage: "searching", label: "근거 검색" })),
        encode(sse("stage", { stage: "generating", label: "답변 작성" })),
        encode(sse("result", RESULT)),
      ]);

    const { events, outcome } = await run({ question: "q" });

    expect(events.map((event) => event.type)).toEqual(["turn", "stage", "stage", "result"]);
    expect(events[0]).toEqual({ type: "turn", conversationId: "c1", turnId: "t1" });
    expect(events[1]).toEqual({ type: "stage", stage: "searching", label: "근거 검색" });
    expect(events[3]).toMatchObject({ type: "result", result: { status: "answered", retrieval_path: "hybrid" } });
    expect(outcome).toEqual({ terminal: true });
  });

  it("reads events whose bytes arrive one at a time, including a Korean label split mid-character", async () => {
    const whole = encode(sse("stage", { stage: "searching", label: "근거 검색" }) + sse("result", RESULT));
    queryAnswer = () => chunked(Array.from(whole, (byte) => Uint8Array.of(byte)));

    const { events } = await run({ question: "q" });

    expect(events[0]).toEqual({ type: "stage", stage: "searching", label: "근거 검색" });
    expect(events[1].type).toBe("result");
  });

  it("maps an error event with the problem fields", async () => {
    queryAnswer = () => chunked([encode(sse("error", { code: "SEARCH_UNAVAILABLE", request_id: "req-1", title: "검색을 완료하지 못했습니다", detail: "잠시 뒤" }))]);

    const { events, outcome } = await run({ question: "q" });

    expect(events).toEqual([{ type: "error", code: "SEARCH_UNAVAILABLE", requestId: "req-1", title: "검색을 완료하지 못했습니다", detail: "잠시 뒤" }]);
    expect(outcome.terminal).toBe(true);
  });

  it("reports that the stream ended without a result", async () => {
    queryAnswer = () => chunked([encode(sse("turn", { conversation_id: "c1", turn_id: "t1" })), encode(sse("stage", { stage: "searching", label: "근거 검색" }))]);

    const { outcome } = await run({ question: "q" });

    expect(outcome).toEqual({ terminal: false });
  });

  it("skips events it does not know and data that is not JSON", async () => {
    queryAnswer = () => chunked([encode("event: weird\ndata: {}\n\n"), encode("event: result\ndata: {not json\n\n"), encode(sse("turn", { conversation_id: "c1", turn_id: "t1" }))]);

    const { events, outcome } = await run({ question: "q" });

    expect(events.map((event) => event.type)).toEqual(["turn"]);
    expect(outcome.terminal).toBe(false);
  });

  it("throws NetworkError when the connection drops in the middle of the stream", async () => {
    queryAnswer = () => chunked([encode(sse("turn", { conversation_id: "c1", turn_id: "t1" }))], { failAfter: true });
    const events: QueryEvent[] = [];

    await expect(streamQuery("o1", { question: "q" }, { onEvent: (event) => events.push(event) })).rejects.toBeInstanceOf(NetworkError);
    expect(events.map((event) => event.type)).toEqual(["turn"]);
  });

  it("throws the ApiError of a refusal before the stream and never reads a body", async () => {
    queryAnswer = () => new Response(JSON.stringify({ code: "RATE_LIMITED", reason: "APP_RATE_LIMITED" }), { status: 429, headers: { "Content-Type": "application/problem+json" } });

    const error = await run({ question: "q" }).catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).problem.reason).toBe("APP_RATE_LIMITED");
  });

  it("does not announce a 401 as a session expiry (the screen shows its own dialog)", async () => {
    // 같은 질의 요청을 두 번 하면 apiStream의 expectUnauthorized가 켜져 있다는 뜻이다: 알림 구독이 없어도 ApiError(401)만 올라온다.
    queryAnswer = () => new Response(JSON.stringify({ code: "AUTH_REQUIRED" }), { status: 401, headers: { "Content-Type": "application/problem+json" } });

    const error = await run({ question: "q" }).catch((caught: unknown) => caught);

    expect((error as ApiError).status).toBe(401);
  });

  it("stops reading and rejects with AbortError when the caller aborts", async () => {
    const controller = new AbortController();
    let cancelled = false;
    queryAnswer = () =>
      new Response(
        new ReadableStream<Uint8Array>({
          pull: () => new Promise(() => undefined), // 아무것도 오지 않는 연결
          cancel: () => {
            cancelled = true;
          },
        }),
        { status: 200 },
      );

    const pending = run({ question: "q" }, controller.signal);
    await new Promise((resolve) => setTimeout(resolve, 10));
    controller.abort();

    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(cancelled).toBe(true);
  });
});

describe("conversation and seed question reads", () => {
  it("reads seed questions", async () => {
    queryAnswer = () => new Response(JSON.stringify({ results: [{ id: "s1", text: "발주 전에 어떤 승인이 필요한가요?" }] }));

    expect(await fetchSeedQuestions("o1")).toEqual([{ id: "s1", text: "발주 전에 어떤 승인이 필요한가요?" }]);
    expect(sent.find((call) => call.url.includes("seed-questions"))!.url).toBe("/api/v1/organizations/o1/seed-questions/");
  });

  it("opens a conversation by id", async () => {
    queryAnswer = () => new Response(JSON.stringify({ id: "c1", title: "t", updated_at: "x", turns: [] }));

    expect((await fetchConversation("o1", "c1")).id).toBe("c1");
    expect(sent.find((call) => call.url.includes("/conversations/c1/"))!.url).toBe("/api/v1/organizations/o1/conversations/c1/");
  });

  it("deletes a conversation with DELETE and the CSRF token", async () => {
    queryAnswer = () => new Response(null, { status: 204 });

    await deleteConversation("o1", "c1");

    const call = sent.find((item) => item.url.includes("/conversations/c1/"))!;
    expect(call.init.method).toBe("DELETE");
    expect((call.init.headers as Record<string, string>)["X-CSRFToken"]).toBe("t");
  });
});
