import type { Session } from "./api/auth";

export const askPath = (orgId: string) => `/o/${orgId}/ask`;
/** 탐색기의 [이 폴더에 질문]: 질의 화면으로 가며 폴더 id를 주소에 싣는다. 범위 칩을 채우는 일은 질의 화면(이슈 15)이 맡는다. */
export const askInFolderPath = (orgId: string, folderId: string) => `/o/${orgId}/ask?folder=${folderId}`;
export const documentsPath = (orgId: string) => `/o/${orgId}/documents`;
export const accessCheckPath = (orgId: string) => `/o/${orgId}/access-check`;

export function loginPath(options: { next?: string; expired?: boolean } = {}): string {
  const query = new URLSearchParams();
  if (options.expired) query.set("expired", "1");
  if (options.next) query.set("next", options.next);
  const text = query.toString();
  return text ? `/login?${text}` : "/login";
}

/** 로그인 직후 갈 곳. 소속 1곳이면 질의, 여러 곳이면 조직 선택, 없으면 null(화면이 "조직 없음"을 보인다). */
export function landingPath(session: Session): string | null {
  if (session.organizations.length === 1) return askPath(session.organizations[0].id);
  if (session.organizations.length > 1) return "/organizations";
  return null;
}

const ORG_PATH = /^\/o\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(\/|$)/i;

/** 복귀 위치(next)는 같은 오리진의 조직 안 경로이고 지금도 소속인 조직일 때만 쓴다. 그 밖은 null(열린 리다이렉트와 조직 존재 노출 방지). */
export function safeNext(next: string | null | undefined, session: Session): string | null {
  if (!next || next.startsWith("//") || next.includes("\\")) return null;
  const match = ORG_PATH.exec(next);
  if (!match) return null;
  const orgId = match[1].toLowerCase();
  return session.organizations.some((organization) => organization.id.toLowerCase() === orgId) ? next : null;
}
/** KH-S09 문서 편집기(ADMIN 전용). */
export const editPath = (orgId: string, documentId: string) => `/o/${orgId}/documents/${documentId}/edit`;
/** KH-S05 문서 상세. */
export const documentPath = (orgId: string, documentId: string) => `/o/${orgId}/documents/${documentId}`;

/**
 * KH-S10 열람 전용 문서 화면. 인용에서 올 때 인용한 버전(`version_id`)과 위치(`loc`, 위치 JSON, 여럿 가능)를 주소에 싣는다.
 * 서버가 버전과 접근을 판정하고(활성 버전이 아니면 `notice`), 위치는 강조에만 쓴다.
 */
export function viewPath(orgId: string, documentId: string, cited: { versionId?: string | null; locators?: readonly unknown[] } = {}): string {
  const query = new URLSearchParams();
  if (cited.versionId) query.set("version_id", cited.versionId);
  for (const locator of cited.locators ?? []) query.append("loc", JSON.stringify(locator));
  const text = query.toString();
  return `/o/${orgId}/view/${documentId}${text ? `?${text}` : ""}`;
}
