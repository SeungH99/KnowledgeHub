import { apiRequest } from "./client";

// 접근 판정 확인 API(API 명세서 6절, KH-S07). 읽기 요청이라 키가 필요 없다. 범위 밖 대상은 목록에 나오지 않는다.

type Page<T> = { count: number; next: number | null; previous: number | null; results: T[] };

export type AccessUser = { id: string; display_name: string; role: "ADMIN" | "MEMBER" | "DEMO" };
export type AccessDocument = { id: string; title: string };
export type ReasonCode = "MEMBERSHIP" | "DEPARTMENT" | "DELETED" | "ACTIVE_VERSION";
export type AccessVerdict = {
  user: { id: string; display_name: string };
  document: { id: string; title: string };
  allowed: boolean;
  reasons: { code: ReasonCode; passed: boolean }[];
  decided_at: string;
};

const orgPath = (orgId: string) => `/organizations/${orgId}/access-check/`;
const withQuery = (path: string, query: string) => (query ? `${path}?q=${encodeURIComponent(query)}` : path);

export async function searchAccessUsers(orgId: string, query: string, signal?: AbortSignal): Promise<AccessUser[]> {
  return (await apiRequest<Page<AccessUser>>(withQuery(`${orgPath(orgId)}users/`, query), { signal })).results;
}

export async function searchAccessDocuments(orgId: string, query: string, signal?: AbortSignal): Promise<AccessDocument[]> {
  return (await apiRequest<Page<AccessDocument>>(withQuery(`${orgPath(orgId)}documents/`, query), { signal })).results;
}

export function fetchAccessCheck(orgId: string, userId: string, documentId: string, signal?: AbortSignal): Promise<AccessVerdict> {
  return apiRequest<AccessVerdict>(`${orgPath(orgId)}?user_id=${encodeURIComponent(userId)}&document_id=${encodeURIComponent(documentId)}`, { signal });
}
