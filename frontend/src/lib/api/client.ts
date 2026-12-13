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
  /** 응답을 브라우저 캐시에 읽지도 쓰지도 않는다. 열람 응답(청크, 문서 화면, 원문)은 서버도 `no-store, private`이고 요청마다 판정한다(확장 D57). */
  noStore?: boolean;
  /** 페이지를 떠나는 중에도 브라우저가 요청을 끝내게 한다(편집기의 마지막 임시 저장). 본문은 64 KiB까지만 허용된다. */
  keepalive?: boolean;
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

    const response = await send(path, { method, headers, body, signal: options.signal, ...(options.noStore ? { cache: "no-store" as const } : {}), ...(options.keepalive ? { keepalive: true } : {}) });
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

/** GET 응답을 글자로 읽는다(열람 화면의 정화 HTML). 오류와 세션 만료 알림은 apiRequest와 같고 응답은 캐시하지 않는다. */
export async function apiText(path: string, options: { signal?: AbortSignal; headers?: Record<string, string> } = {}): Promise<string> {
  const response = await send(path, { method: "GET", headers: { Accept: "*/*", ...options.headers }, signal: options.signal, cache: "no-store" });
  if (response.ok) return response.text();
  const error = await readProblem(response);
  if (error.status === 401 && error.code === "AUTH_REQUIRED") {
    for (const listener of unauthorizedListeners) listener();
  }
  throw error;
}

type UploadOptions = {
  body: FormData;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** 보낸 비율(0~1). 브라우저가 올리는 바이트를 직접 안다(DR43). */
  onProgress?: (fraction: number) => void;
};

function problemFromText(status: number, text: string): ApiError {
  let problem: Record<string, unknown> = {};
  try {
    const parsed: unknown = JSON.parse(text);
    if (parsed && typeof parsed === "object") problem = parsed as Record<string, unknown>;
  } catch {
    // JSON이 아니다(프록시나 edge가 낸 HTML). code는 UNKNOWN으로 남는다.
  }
  return new ApiError(status, problem);
}

/** fetch에는 업로드 진행 이벤트가 없어 XHR로 보낸다. 답은 상태와 본문 글자만 돌려준다. */
function sendUpload(path: string, headers: Record<string, string>, options: UploadOptions): Promise<{ status: number; text: string }> {
  return new Promise((resolve, reject) => {
    const { signal } = options;
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const xhr = new XMLHttpRequest();
    const onAbort = () => xhr.abort();
    signal?.addEventListener("abort", onAbort, { once: true });
    const done = () => signal?.removeEventListener("abort", onAbort);
    xhr.open("POST", `${API_BASE}${path}`);
    // Content-Type은 브라우저가 multipart 경계와 함께 정한다. 직접 달지 않는다.
    for (const [name, value] of Object.entries({ Accept: "application/json", ...headers })) xhr.setRequestHeader(name, value);
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable && event.total > 0) options.onProgress?.(event.loaded / event.total);
    });
    xhr.addEventListener("load", () => {
      done();
      resolve({ status: xhr.status, text: xhr.responseText });
    });
    xhr.addEventListener("error", () => {
      done();
      reject(new NetworkError());
    });
    xhr.addEventListener("timeout", () => {
      done();
      reject(new NetworkError());
    });
    xhr.addEventListener("abort", () => {
      done();
      reject(new DOMException("Aborted", "AbortError"));
    });
    xhr.send(options.body);
  });
}

/** 파일 올리기(multipart). CSRF 토큰, 세션 만료 알림, 낡은 토큰 한 번 다시 보내기는 apiRequest와 같다. */
export async function apiUpload<T = unknown>(path: string, options: UploadOptions): Promise<T> {
  for (let attempt = 0; ; attempt += 1) {
    const headers = { ...options.headers, "X-CSRFToken": await ensureCsrfToken() };
    const { status, text } = await sendUpload(path, headers, options);
    if (status >= 200 && status < 300) return (status === 204 || !text ? undefined : JSON.parse(text)) as T;

    const error = problemFromText(status, text);
    if (error.code === "CSRF_FAILED" && attempt === 0) {
      resetCsrfToken();
      continue;
    }
    if (error.status === 401 && error.code === "AUTH_REQUIRED") {
      for (const listener of unauthorizedListeners) listener();
    }
    throw error;
  }
}

type StreamOptions = {
  body: unknown;
  signal?: AbortSignal;
  /** 이 요청의 401은 화면이 제자리에서 다룬다(질의 화면의 제자리 로그인 대화상자). 세션 만료 알림으로 로그인 화면에 보내지 않는다. */
  expectUnauthorized?: boolean;
};

/**
 * fetch POST로 SSE(text/event-stream) 응답을 받는다. 스트림 시작 전 오류(401, 403, 400, 404, 429)는 problem+json이라
 * ApiError로 올린다. CSRF 토큰과 낡은 토큰 한 번 다시 보내기는 apiRequest와 같다. 성공이면 본문을 읽지 않은 Response를 돌려준다.
 * 중단(AbortController)은 NetworkError가 아니라 AbortError 그대로 올린다.
 */
export async function apiStream(path: string, options: StreamOptions): Promise<Response> {
  for (let attempt = 0; ; attempt += 1) {
    const headers: Record<string, string> = {
      Accept: "text/event-stream",
      "Content-Type": "application/json",
      "X-CSRFToken": await ensureCsrfToken(),
    };
    let response: Response;
    try {
      response = await fetch(`${API_BASE}${path}`, {
        method: "POST",
        credentials: "same-origin",
        headers,
        body: JSON.stringify(options.body),
        signal: options.signal,
      });
    } catch (error) {
      if (options.signal?.aborted) throw error;
      throw new NetworkError();
    }
    if (response.ok) return response;

    const error = await readProblem(response);
    if (error.code === "CSRF_FAILED" && attempt === 0) {
      resetCsrfToken();
      continue;
    }
    if (error.status === 401 && error.code === "AUTH_REQUIRED" && !options.expectUnauthorized) {
      for (const listener of unauthorizedListeners) listener();
    }
    throw error;
  }
}
