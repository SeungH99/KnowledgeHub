// 같은 오리진 /api/v1/ 클라이언트. 세션 쿠키(HttpOnly)는 브라우저가 들고 있고, 변경 요청마다 X-CSRFToken을 붙인다(API 명세서 1절).
// Next가 /api/v1/ 을 백엔드로 넘긴다(next.config.mjs rewrites).

export const API_BASE = "/api/v1";

/** 서버가 problem+json으로 거절했거나 JSON이 아닌 오류(프록시 HTML 등)를 돌려준 경우. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly title: string;
  readonly detail: string;
  readonly recovery: string;
  readonly problem: Record<string, unknown>;

  constructor(status: number, problem: Record<string, unknown>) {
    const code = typeof problem.code === "string" ? problem.code : "UNKNOWN";
    // 메시지에는 코드와 상태만 둔다. 요청 본문(비밀번호)과 토큰은 어떤 경로로도 싣지 않는다.
    super(`${code} (${status})`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = typeof problem.request_id === "string" ? problem.request_id : null;
    this.title = typeof problem.title === "string" ? problem.title : "";
    this.detail = typeof problem.detail === "string" ? problem.detail : "";
    this.recovery = typeof problem.recovery === "string" ? problem.recovery : "";
    this.problem = problem;
  }
}

/** 서버에 닿지 못했다(오프라인, DNS, 연결 거부). */
export class NetworkError extends Error {
  constructor() {
    super("network");
    this.name = "NetworkError";
  }
}

type RequestOptions = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  /** 추가 요청 머리(쓰기 요청의 Idempotency-Key). CSRF 재시도 때도 그대로 다시 보낸다. */
  headers?: Record<string, string>;
  /** 이 요청의 401은 예상한 답이다(로그인 실패, 세션 확인). 세션 만료 알림을 내지 않는다. */
  expectUnauthorized?: boolean;
};

let csrfToken: string | null = null;
const unauthorizedListeners = new Set<() => void>();

/** 서버가 로그인과 로그아웃 때 CSRF 토큰을 바꾸므로 그때마다 비운다. */
export function resetCsrfToken(): void {
  csrfToken = null;
}

/** 로그인한 뒤 어떤 요청이 401을 받았을 때(세션 만료) 알린다. 해제 함수를 돌려준다. */
export function onUnauthorized(listener: () => void): () => void {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

async function send(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_BASE}${path}`, { credentials: "same-origin", ...init });
  } catch {
    throw new NetworkError();
  }
}

async function readProblem(response: Response): Promise<ApiError> {
  let problem: Record<string, unknown> = {};
  try {
    const parsed: unknown = await response.json();
    if (parsed && typeof parsed === "object") problem = parsed as Record<string, unknown>;
  } catch {
    // JSON이 아니다(프록시나 edge가 낸 HTML). code는 UNKNOWN으로 남는다.
  }
  return new ApiError(response.status, problem);
}

async function ensureCsrfToken(): Promise<string> {
  if (csrfToken) return csrfToken;
  const response = await send("/auth/csrf/", { headers: { Accept: "application/json" } });
  if (!response.ok) throw await readProblem(response);
  const body = (await response.json()) as { csrf_token: string };
  csrfToken = body.csrf_token;
  return csrfToken;
}

export async function apiRequest<T = unknown>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const unsafe = method !== "GET";

  for (let attempt = 0; ; attempt += 1) {
    const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
    if (unsafe) headers["X-CSRFToken"] = await ensureCsrfToken();
    let body: string | undefined;
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.body);
    }

    const response = await send(path, { method, headers, body, signal: options.signal });
    if (response.ok) return (response.status === 204 ? undefined : await response.json()) as T;

    const error = await readProblem(response);
    if (unsafe && error.code === "CSRF_FAILED" && attempt === 0) {
      // 세션이 바뀌어 토큰이 낡았다. 새 토큰으로 한 번만 다시 보낸다.
      resetCsrfToken();
      continue;
    }
    if (error.status === 401 && error.code === "AUTH_REQUIRED" && !options.expectUnauthorized) {
      for (const listener of unauthorizedListeners) listener();
    }
    throw error;
  }
}
