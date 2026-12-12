import { apiRequest, apiUpload } from "./client";
import type { JobFailure } from "./failure-types";
import type { JobStatus } from "./library";
import type { SendOptions } from "./uploads";

// 문서 상세와 작업 API(API 명세서 3절, KH-S05). 상세는 ADMIN의 관리 범위 안 문서만이다(밖은 404).

export type JobKind = "INITIAL" | "REPLACE" | "REINDEX" | "RETRY";
export type JobSummary = {
  id: string;
  kind: JobKind;
  status: JobStatus;
  version_no: number;
  queued_at: string | null;
  finished_at: string | null;
  failure: JobFailure | null;
};
export type DocumentDetail = {
  id: string;
  title: string;
  format: string;
  lifecycle: "DRAFT" | "UPLOAD_PENDING" | "READY";
  pending_expires_at: string | null;
  folder: { id: string; name: string | null };
  visibility: { type: "ORG" | "DEPARTMENTS"; departments: { id: string; name: string }[] };
  editing_by: { display_name: string } | null;
  active_version: { id: string; version_no: number; activated_at: string | null } | null;
  target_job: JobSummary | null;
  updated_at: string;
};

const orgPath = (orgId: string) => `/organizations/${orgId}`;
const write = (key: string) => ({ "Idempotency-Key": key });

export function fetchDocument(orgId: string, documentId: string, signal?: AbortSignal): Promise<DocumentDetail> {
  return apiRequest<DocumentDetail>(`${orgPath(orgId)}/documents/${documentId}/`, { signal });
}

/** 새 버전(원본 교체). 문서와 같은 형식만 받는다(다르면 422 FORMAT_MISMATCH). */
export function replaceDocumentFile(orgId: string, documentId: string, file: File, key: string, options: SendOptions = {}): Promise<unknown> {
  const body = new FormData();
  body.append("file", file);
  return apiUpload(`${orgPath(orgId)}/documents/${documentId}/versions/`, { body, headers: write(key), onProgress: options.onProgress, signal: options.signal });
}

export function reindexDocument(orgId: string, documentId: string, key: string): Promise<unknown> {
  return apiRequest(`${orgPath(orgId)}/documents/${documentId}/reindex/`, { method: "POST", headers: write(key) });
}

export function retryJob(orgId: string, jobId: string, key: string): Promise<unknown> {
  return apiRequest(`${orgPath(orgId)}/jobs/${jobId}/retry/`, { method: "POST", headers: write(key) });
}

export function deleteDocument(orgId: string, documentId: string, key: string): Promise<{ id: string; deleted_at: string }> {
  return apiRequest(`${orgPath(orgId)}/documents/${documentId}/`, { method: "DELETE", headers: write(key) });
}
