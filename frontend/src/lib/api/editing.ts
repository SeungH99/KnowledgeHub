import { apiRequest } from "./client";
import type { DocumentDetail } from "./documents";
import type { FolderScope } from "./library";

// 앱 안 문서 편집 API(API 명세서 3절, 이슈 10). 원문 평문 편집기(마크다운·텍스트)의 `content`와 `source_content`는 원문 문자열이다.
// 쓰기는 모두 Idempotency-Key가 필요하다. 사용자 내용이 든 응답은 브라우저 캐시에 남기지 않는다.

/** 원문 평문 임시 저장의 스키마 버전(서버 EDITOR_SOURCE_SCHEMA_VERSION). */
export const EDITOR_SCHEMA_VERSION = 1;

export type DraftKind = "DRAFT" | "CONFLICT_COPY";
export type DraftBody = { id: string; base_version_id: string | null; kind: DraftKind; schema_version: number; content: string; updated_at: string };
export type Lease = { token: string; expires_at: string };
export type LatestVersion = { id: string; version_no: number } | null;

/** 편집 시작과 충돌 사본 전환의 응답. 읽기 전용이면 lease는 null이고 locked_by가 있다. */
export type EditSession = {
  read_only: boolean;
  lease: Lease | null;
  locked_by: { display_name: string } | null;
  draft: DraftBody | null;
  latest_version: LatestVersion;
  source_content: string | null;
};
export type ConflictCopyResult = EditSession & { conflict_copy: { id: string; updated_at: string } };
export type SaveResult = DocumentDetail & { job: { id: string; status: string; version_no: number }; version: { id: string; version_no: number }; draft: { id: string; base_version_id: string } };

const orgPath = (orgId: string) => `/organizations/${orgId}`;
const documentPath = (orgId: string, documentId: string) => `${orgPath(orgId)}/documents/${documentId}`;
const write = (key: string) => ({ "Idempotency-Key": key });

export function startEditing(orgId: string, documentId: string, key: string, signal?: AbortSignal): Promise<EditSession> {
  return apiRequest<EditSession>(`${documentPath(orgId, documentId)}/edit-lease/`, { method: "POST", headers: write(key), signal, noStore: true });
}

export type DraftPut = { draftId: string; baseVersionId: string | null; leaseToken: string; content: string };

/** 자동 저장. 성공하면 임대가 연장된다. 409 EDIT_LEASE_LOST·VERSION_CONFLICT, 413 LIMIT_EXCEEDED, 422 EDITOR_SCHEMA_VIOLATION은 호출하는 쪽이 가른다. */
export function putDraft(orgId: string, documentId: string, draft: DraftPut, key: string, options: { keepalive?: boolean; signal?: AbortSignal } = {}): Promise<{ updated_at: string; lease: { expires_at: string } }> {
  return apiRequest(`${documentPath(orgId, documentId)}/draft/`, {
    method: "PUT",
    body: { draft_id: draft.draftId, base_version_id: draft.baseVersionId, lease_token: draft.leaseToken, schema_version: EDITOR_SCHEMA_VERSION, content: draft.content },
    headers: write(key),
    keepalive: options.keepalive,
    signal: options.signal,
  });
}

/** [저장해 새 버전 만들기]. 내용은 보내지 않고 서버의 내 임시 저장이 저장된다. 첫 저장만 scope를 싣는다. */
export function saveDocument(orgId: string, documentId: string, input: { draftId: string; leaseToken: string; scope?: FolderScope }, key: string): Promise<SaveResult> {
  const body: Record<string, unknown> = { draft_id: input.draftId, lease_token: input.leaseToken };
  if (input.scope) body.scope = input.scope;
  return apiRequest<SaveResult>(`${documentPath(orgId, documentId)}/save/`, { method: "POST", body, headers: write(key) });
}

/** [내 내용 복사하고 최신 버전 열기]. 이전 충돌 사본은 사용자가 덮기를 고른 요청(replaceExisting)에서만 덮는다. */
export function convertToConflictCopy(orgId: string, documentId: string, input: { draftId: string; replaceExisting: boolean }, key: string): Promise<ConflictCopyResult> {
  const body: Record<string, unknown> = { draft_id: input.draftId };
  if (input.replaceExisting) body.replace_existing = true;
  return apiRequest<ConflictCopyResult>(`${documentPath(orgId, documentId)}/draft/conflict-copy/`, { method: "POST", body, headers: write(key), noStore: true });
}

/** 내 충돌 사본("내 이전 내용"). 없으면 404다. */
export function readConflictCopy(orgId: string, documentId: string, signal?: AbortSignal): Promise<DraftBody> {
  return apiRequest<DraftBody>(`${documentPath(orgId, documentId)}/conflict-copy/`, { signal, noStore: true });
}
