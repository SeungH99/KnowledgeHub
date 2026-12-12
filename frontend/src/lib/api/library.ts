import { apiRequest } from "./client";
import { clearFolderCache, rememberFolders } from "./folder-cache";
import type { JobFailure } from "./failure-types";

// 라이브러리 API(API 명세서 3절). 조직 경로 아래 폴더, 문서, 형식 표. 쓰기는 모두 Idempotency-Key가 필요하다(1절 쓰기 키).

export type FolderScope = { visibility: "ORG" | "DEPARTMENTS"; department_ids: string[] };
/** MEMBER·DEMO는 id, parent_id, name, has_children뿐이다. default_scope와 created_by_user_id는 ADMIN만 받는다. */
export type FolderItem = {
  id: string;
  parent_id: string | null;
  name: string;
  has_children: boolean;
  default_scope?: FolderScope;
  created_by_user_id?: string | null;
};

export type JobStatus = "QUEUED" | "RUNNING" | "READY" | "FAILED";
/** MEMBER·DEMO와 관리 범위 밖 문서는 id, title, format, folder_id, updated_at(과 can_manage)뿐이다. 나머지는 관리 범위 안 문서의 상세 필드다. */
export type DocumentItem = {
  id: string;
  title: string;
  format: string;
  folder_id: string;
  updated_at: string;
  can_manage?: boolean;
  lifecycle?: "DRAFT" | "UPLOAD_PENDING" | "READY";
  /** 파일 대기 문서가 "업로드 안 됨"이 되는 때(서버 값). */
  pending_expires_at?: string | null;
  visibility?: { type: "ORG" | "DEPARTMENTS"; departments: { id: string; name: string }[] };
  editing_by?: { display_name: string } | null;
  active_version?: { version_no: number } | null;
  /** 최근 작업. failure는 실패일 때만 값이 있다. */
  target_job?: { id?: string; status: JobStatus; version_no: number; failure?: JobFailure | null } | null;
};

export type FormatItem = {
  format: string;
  label: string;
  extensions: string[];
  edit_grade: "UPLOAD_ONLY" | "SOURCE_TEXT" | "RICH_TEXT" | "TABLE_VALUES" | "SLIDE_FORM";
  icon_key: string;
  /** 형식별 파일 크기 상한(바이트). */
  max_bytes?: number;
};

type Page<T> = { count: number; next: number | null; previous: number | null; results: T[] };

const PAGE_SIZE = 100;
const MAX_PAGES = 50;

/** 쪽 번호 목록(1절)의 모든 쪽을 차례로 읽는다. */
async function readAll<T>(path: string, query: Record<string, string>, signal?: AbortSignal): Promise<T[]> {
  const items: T[] = [];
  let page: number | null = 1;
  for (let guard = 0; page !== null && guard < MAX_PAGES; guard += 1) {
    const params = new URLSearchParams({ page_size: String(PAGE_SIZE), ...query });
    if (page > 1) params.set("page", String(page));
    const body: Page<T> = await apiRequest<Page<T>>(`${path}?${params}`, { signal });
    items.push(...body.results);
    page = body.next;
  }
  return items;
}

const orgPath = (orgId: string) => `/organizations/${orgId}`;
const write = (key: string) => ({ "Idempotency-Key": key });

/** parentId가 null이면 조직 루트 폴더 하나, 아니면 그 폴더의 직접 자식(지연 로딩). */
export async function fetchFolders(orgId: string, parentId: string | null, signal?: AbortSignal): Promise<FolderItem[]> {
  const folders = await readAll<FolderItem>(`${orgPath(orgId)}/folders/`, parentId ? { parent_id: parentId } : {}, signal);
  rememberFolders(orgId, folders);
  return folders;
}

/** 폴더를 바꾸는 쓰기가 성공하면 그 조직의 폴더 기억(folder-cache.ts)을 버린다. */
async function changed<T>(orgId: string, request: Promise<T>): Promise<T> {
  const result = await request;
  clearFolderCache(orgId);
  return result;
}

export function fetchDocuments(orgId: string, folderId: string, signal?: AbortSignal): Promise<DocumentItem[]> {
  return readAll<DocumentItem>(`${orgPath(orgId)}/documents/`, { folder_id: folderId }, signal);
}

export function fetchFormats(orgId: string, signal?: AbortSignal): Promise<FormatItem[]> {
  return readAll<FormatItem>(`${orgPath(orgId)}/formats/`, {}, signal);
}

export function createFolder(orgId: string, parentId: string, name: string, key: string): Promise<FolderItem> {
  return changed(orgId, apiRequest<FolderItem>(`${orgPath(orgId)}/folders/`, { method: "POST", body: { parent_id: parentId, name }, headers: write(key) }));
}

export function renameFolder(orgId: string, folderId: string, name: string, key: string): Promise<FolderItem> {
  return changed(orgId, apiRequest<FolderItem>(`${orgPath(orgId)}/folders/${folderId}/`, { method: "PATCH", body: { name }, headers: write(key) }));
}

export function moveFolder(orgId: string, folderId: string, newParentId: string, key: string): Promise<FolderItem> {
  return changed(
    orgId,
    apiRequest<FolderItem>(`${orgPath(orgId)}/folders/${folderId}/move/`, {
      method: "POST",
      body: { new_parent_id: newParentId },
      headers: write(key),
    }),
  );
}

export function deleteFolder(orgId: string, folderId: string, key: string): Promise<{ id: string; deleted_at: string }> {
  return changed(orgId, apiRequest<{ id: string; deleted_at: string }>(`${orgPath(orgId)}/folders/${folderId}/`, { method: "DELETE", headers: write(key) }));
}

export function createDocument(orgId: string, folderId: string, title: string, format: string, key: string): Promise<DocumentItem> {
  return apiRequest<DocumentItem>(`${orgPath(orgId)}/folders/${folderId}/documents/`, {
    method: "POST",
    body: { title, format },
    headers: write(key),
  });
}
