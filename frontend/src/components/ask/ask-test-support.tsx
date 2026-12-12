import { render } from "@testing-library/react";
import { StrictMode } from "react";
import { vi } from "vitest";
import { SessionProvider } from "@/lib/session";
import type { ConversationDetail, QueryResult } from "@/lib/api/queries";
import { AskProvider } from "./use-ask";
import { AskScreen } from "./ask-screen";

// 질의 화면 시험 공용 도구: 가짜 서버(시드 질문, 폴더, 대화, SSE 질의)와 주소 흉내.

export const ORG = "11111111-1111-4111-8111-111111111111";
export const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": status >= 400 ? "application/problem+json" : "application/json" } });
export const problem = (status: number, body: Record<string, unknown>) => json(body, status);
export const encode = (text: string) => new TextEncoder().encode(text);
export const sse = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

export const folder = (id: string, name: string, parent: string | null, has = false) => ({ id, parent_id: parent, name, has_children: has });
export const FOLDERS = [folder("root", "새봄유통", null, true), folder("f-purchasing", "구매 규정", "root"), folder("f-expense", "경비", "root")];

export const citation = (id: string, title: string, label: string, text = "제3조(사전 승인) 모든 발주는 승인을 받는다.") => ({
  id,
  chunk_id: `k-${id}`,
  document: { id: `d-${id}`, title },
  version: { id: `v-${id}`, version_no: 1 },
  locator: {},
  location_label: label,
  paragraphs: [{ block_index: 0, text }],
  file_url: `/f/${id}`,
});
export const ANSWERED: QueryResult = {
  query_id: "q1",
  status: "answered",
  reason: "GENERATED",
  message: null,
  answer: { blocks: [{ text: "발주 전에 팀장 승인이 필요합니다.", citation_ids: ["c1"] }, { text: "견적 비교표를 붙입니다.", citation_ids: ["c2"] }] },
  citations: [citation("c1", "구매 승인 절차", "2쪽"), citation("c2", "견적 비교 양식 안내", "시트 Sheet1, A26:F50")],
  evidence: [],
  retrieval_path: "hybrid",
  decided_at: "2026-12-12T09:30:00Z",
};
export const WITHHELD: QueryResult = { query_id: "q2", status: "withheld", reason: "NO_ALLOWED_EVIDENCE", message: "고정", answer: null, citations: [], evidence: [], retrieval_path: "hybrid", decided_at: "2026-12-12T09:31:00Z" };

/** 테스트가 한 조각씩 밀어 넣는 SSE 응답. */
export function liveStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  let signal: AbortSignal | null | undefined;
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c;
    },
    cancel() {
      cancelled = true;
    },
  });
  let cancelled = false;
  return {
    response: () => new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
    push: (text: string) => controller.enqueue(encode(text)),
    close: () => controller.close(),
    setSignal: (value: AbortSignal | null | undefined) => {
      signal = value;
    },
    get aborted() {
      return Boolean(signal?.aborted) || cancelled;
    },
  };
}
export const completeStream = (...events: string[]) =>
  new Response(new ReadableStream<Uint8Array>({ start: (c) => { for (const event of events) c.enqueue(encode(event)); c.close(); } }), { status: 200, headers: { "Content-Type": "text/event-stream" } });

export type Server = {
  seeds: Array<{ id: string; text: string }>;
  folders: ReturnType<typeof folder>[];
  conversations: Record<string, ConversationDetail>;
  /** 다음 질의 요청에 대한 응답을 만든다. */
  query: (body: Record<string, unknown>, signal: AbortSignal | null | undefined) => Response | Promise<Response>;
  queries: Array<Record<string, unknown>>;
  calls: string[];
  /** 제자리 로그인(POST /auth/login/)에 대한 응답. */
  login: (body: Record<string, unknown>) => Response;
  logins: Array<Record<string, unknown>>;
};

export const SESSION = { user_id: "7", user: { display_name: "김서연" }, organizations: [{ id: ORG, name: "새봄유통", role: "MEMBER" }] };

export function makeServer(): Server {
  return {
    seeds: [
      { id: "s1", text: "발주 전에 어떤 승인이 필요한가요?" },
      { id: "s2", text: "견적은 몇 곳에서 받아야 하나요?" },
    ],
    folders: FOLDERS,
    conversations: {},
    query: () => completeStream(),
    queries: [],
    calls: [],
    login: () => json(SESSION),
    logins: [],
  };
}

export function installServer(server: Server) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const method = init.method ?? "GET";
      server.calls.push(`${method} ${url}`);
      if (url.endsWith("/auth/csrf/")) return json({ csrf_token: "t" });
      if (url.endsWith("/auth/session/")) return json(SESSION);
      if (url.endsWith("/auth/login/")) {
        const body = JSON.parse(init.body as string) as Record<string, unknown>;
        server.logins.push(body);
        return server.login(body);
      }
      if (url.includes("/seed-questions/")) return json({ results: server.seeds });
      if (url.includes("/folders/")) {
        const parent = new URL(url, "http://x").searchParams.get("parent_id");
        const results = server.folders.filter((item) => item.parent_id === parent);
        return json({ count: results.length, next: null, previous: null, results });
      }
      const opened = /\/conversations\/([^/]+)\/$/.exec(url);
      if (opened && method === "GET") {
        const found = server.conversations[opened[1]];
        return found ? json(found) : problem(404, { code: "NOT_FOUND" });
      }
      if (url.endsWith("/queries/")) {
        const body = JSON.parse(init.body as string) as Record<string, unknown>;
        server.queries.push(body);
        return server.query(body, init.signal);
      }
      return json({});
    }),
  );
}

export type NavState = { pathname: string; search: string };

/** 질의 화면을 그린다. next/navigation은 시험 파일에서 nav 객체를 읽도록 모의한다. */
export function mountAsk(options: { isAdmin?: boolean; role?: "ADMIN" | "MEMBER" | "DEMO"; reload?: () => void; userId?: string; strict?: boolean } = {}) {
  const reload = options.reload ?? vi.fn();
  const role = options.isAdmin ? "ADMIN" : (options.role ?? "MEMBER");
  let userId = options.userId ?? "7";
  const body = () => (
    <SessionProvider>
      <AskProvider orgId={ORG} userId={userId} role={role} conversations={{ reload }}>
        <AskScreen />
      </AskProvider>
    </SessionProvider>
  );
  // next dev는 StrictMode라 효과를 두 번 돌린다(마운트, 정리, 다시 마운트).
  const view = () => (options.strict ? <StrictMode>{body()}</StrictMode> : body());
  const result = render(view());
  return {
    ...result,
    reload,
    /** 같은 화면을 다시 그린다. userId를 주면 계정이 바뀐 것이다(체험 계정 전환, 다른 사용자로 로그인). */
    rerenderAsk: (next: { userId?: string } = {}) => {
      if (next.userId) userId = next.userId;
      result.rerender(view());
    },
  };
}

export const turn = (id: string, over: Partial<ConversationDetail["turns"][number]> = {}): ConversationDetail["turns"][number] => ({
  id,
  position: 0,
  status: "done",
  question: "발주 전에 어떤 승인이 필요한가요?",
  scope: null,
  hidden: false,
  result: { query_id: "q", status: "answered", reason: "GENERATED", message: null, answer: ANSWERED.answer, citations: ANSWERED.citations, evidence: [] },
  ...over,
});
export const conversation = (id: string, turns: ConversationDetail["turns"]): ConversationDetail => ({ id, title: turns[0]?.question ?? "", updated_at: "x", turns: turns.map((entry, index) => ({ ...entry, position: index })) });
