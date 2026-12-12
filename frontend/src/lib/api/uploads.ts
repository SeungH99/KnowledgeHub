import { apiRequest, apiUpload } from "./client";
import type { JobFailure } from "./failure-types";
import type { FolderScope } from "./library";

// 올리기 묶음 API(API 명세서 3절 upload-batches, documents/{id}/file/). 쓰기는 모두 Idempotency-Key가 필요하다.

export type SkipReason = "FILE_UNSUPPORTED_TYPE" | "FILE_TOO_LARGE";
export type SkippedFile = { relative_path: string; reason: SkipReason };
/** 파일 단계: 파일 대기, 업로드 안 됨(24시간 안에 안 올라옴), 또는 그 문서 목표 작업의 상태. */
export type FileStage = "UPLOAD_PENDING" | "UPLOAD_EXPIRED" | "QUEUED" | "RUNNING" | "READY" | "FAILED";
export type BatchFile = { document_id: string; title: string; stage: FileStage; failure: JobFailure | null };
export type BatchFolder = { folder_id: string; name: string; done: number; in_progress: number; failed: number };
export type BatchSummary = {
  id: string;
  status: "OPEN" | "CANCELLED";
  created_at: string;
  folders: BatchFolder[];
  files: BatchFile[];
  skipped: SkippedFile[];
};
export type CreatedBatch = {
  id: string;
  status: "OPEN" | "CANCELLED";
  created_at: string;
  documents: { id: string; relative_path: string; title: string; folder_id: string }[];
  skipped: SkippedFile[];
};
export type NewBatch = { targetFolderId: string; scope: FolderScope; items: { relative_path: string; size: number }[] };

const orgPath = (orgId: string) => `/organizations/${orgId}`;
const write = (key: string) => ({ "Idempotency-Key": key });

export function createUploadBatch(orgId: string, batch: NewBatch, key: string): Promise<CreatedBatch> {
  return apiRequest<CreatedBatch>(`${orgPath(orgId)}/upload-batches/`, {
    method: "POST",
    body: { target_folder_id: batch.targetFolderId, scope: batch.scope, items: batch.items },
    headers: write(key),
  });
}

export function fetchUploadBatch(orgId: string, batchId: string, signal?: AbortSignal): Promise<BatchSummary> {
  return apiRequest<BatchSummary>(`${orgPath(orgId)}/upload-batches/${batchId}/`, { signal });
}

export function cancelUploadBatch(orgId: string, batchId: string, key: string): Promise<BatchSummary> {
  return apiRequest<BatchSummary>(`${orgPath(orgId)}/upload-batches/${batchId}/cancel/`, { method: "POST", headers: write(key) });
}

export type SendOptions = { onProgress?: (fraction: number) => void; signal?: AbortSignal };

/** 파일 대기 문서에 파일 하나를 보낸다(문서 하나에 파일 하나). 같은 키의 다시 보내기는 서버가 저장한 202를 재생한다. */
export function sendDocumentFile(orgId: string, documentId: string, file: File, key: string, options: SendOptions = {}): Promise<unknown> {
  const body = new FormData();
  body.append("file", file);
  return apiUpload(`${orgPath(orgId)}/documents/${documentId}/file/`, { body, headers: write(key), onProgress: options.onProgress, signal: options.signal });
}
