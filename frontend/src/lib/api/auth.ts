import { apiRequest, resetCsrfToken, ApiError } from "./client";

export type Role = "ADMIN" | "MEMBER" | "DEMO";
/** ADMIN의 관리 범위(세션 응답). ORG_ALL은 조직 전체, DEPARTMENT는 자기 부서, null은 범위 행이 없어 읽기만 한다. ADMIN이 아니면 늘 null. */
export type AdminScope = "ORG_ALL" | "DEPARTMENT" | null;
export type Organization = { id: string; name: string; role: Role; admin_scope?: AdminScope };
export type Session = { user_id: string; user: { display_name: string }; organizations: Organization[] };

/** 세션이 없으면(401) null. 방문자가 처음 오는 정상 경로라 예외로 올리지 않는다. */
export async function fetchSession(): Promise<Session | null> {
  try {
    return await apiRequest<Session>("/auth/session/", { expectUnauthorized: true });
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

// 서버가 로그인과 로그아웃 때 세션 ID와 CSRF 토큰을 바꾸므로 성공과 실패 모두 캐시한 토큰을 버린다.
export async function login(username: string, password: string): Promise<Session> {
  try {
    return await apiRequest<Session>("/auth/login/", { method: "POST", body: { username, password }, expectUnauthorized: true });
  } finally {
    resetCsrfToken();
  }
}

export async function demoLogin(account: string): Promise<Session> {
  try {
    return await apiRequest<Session>("/auth/demo-login/", { method: "POST", body: { account }, expectUnauthorized: true });
  } finally {
    resetCsrfToken();
  }
}

export async function logout(): Promise<void> {
  try {
    await apiRequest<void>("/auth/logout/", { method: "POST" });
  } finally {
    resetCsrfToken();
  }
}

export type ConversationSummary = { id: string; title: string; updated_at: string };
export type ConversationPage = { results: ConversationSummary[]; next: string | null };

/** 사이드바 지난 대화 목록의 첫 쪽(커서 방식, 최근 순). */
export function fetchConversations(orgId: string, signal?: AbortSignal): Promise<ConversationPage> {
  return apiRequest<ConversationPage>(`/organizations/${orgId}/conversations/`, { signal });
}

// 체험 계정 세 개. 식별자는 백엔드 seed_demo의 username이다(모두 가상, 비밀번호 없음). 서버가 목록을 주는 API는 없다.
// visible은 "볼 수 있는 자료" 한 줄(화면정의서 DR14, DR28). 볼 수 없는 문서가 있다는 사실은 말하지 않는다.
export type DemoAccount = { account: string; label: string; displayName: string; visible: string };
export const DEMO_ACCOUNTS: readonly DemoAccount[] = [
  { account: "demo-purchasing", label: "새봄유통 구매팀", displayName: "체험 구매팀", visible: "새봄유통 공통 규정과 구매팀 규정을 볼 수 있습니다." },
  { account: "demo-sales", label: "새봄유통 영업팀", displayName: "체험 영업팀", visible: "새봄유통 공통 규정을 볼 수 있습니다." },
  { account: "demo-hanbit", label: "한빛유통", displayName: "체험 한빛유통", visible: "한빛유통 공통 규정을 볼 수 있습니다." },
];

/** 세션이 체험 계정이면 어느 계정인지(세션 응답에는 username이 없어 표시 이름으로 알아보되, DEMO 멤버십이 있을 때만 맞춘다). */
export function demoAccountOf(session: Session): DemoAccount | null {
  if (!session.organizations.some((organization) => organization.role === "DEMO")) return null;
  return DEMO_ACCOUNTS.find((account) => account.displayName === session.user.display_name) ?? null;
}
