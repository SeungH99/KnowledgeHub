import type { FakeDoc, FakeFolder, FakeServer } from "./test-support";

// 시험용 가짜 서버의 올리기·문서 상세·접근 판정 부분. 서버 규칙 중 화면에 보이는 것만 흉내 낸다(묶음 접수, 건너뜀 판정, 파일 대기 채우기, 작업 진행,
// 같은 키 재전송의 재생, 24시간 업로드 안 됨, 취소와 도착의 경합).

const MIB = 1024 * 1024;
export const LIMITS: Record<string, { format: string; max: number }> = {
  ".pdf": { format: "pdf", max: 25 * MIB },
  ".md": { format: "md", max: 2 * MIB },
  ".txt": { format: "txt", max: 2 * MIB },
};
export const BATCH_MAX_FILES = 50;

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const problem = (status: number, code: string, extra: Record<string, unknown> = {}) =>
  new Response(JSON.stringify({ status, code, title: code, detail: "", request_id: "req-1", recovery: "", ...extra }), {
    status,
    headers: { "Content-Type": "application/problem+json" },
  });
const extensionOf = (name: string) => {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot).toLowerCase() : "";
};

export type FakeBatch = {
  id: string;
  status: "OPEN" | "CANCELLED";
  createdAt: string;
  skipped: { relative_path: string; reason: string }[];
  documentIds: string[];
};
export type Failure = { code: string; message: string; next_action: "REPLACE_FILE" | "RETRY" | "CONTACT_OPERATOR" };

export class UploadState {
  batches: FakeBatch[] = [];
  /** 이 제목의 파일은 색인이 이 사유로 실패한다. */
  failTitles = new Map<string, Failure>();
  /** 키별로 이미 처리한 파일 접수(같은 키 재전송은 같은 202를 돌려주고 새 작업을 만들지 않는다). */
  processed = new Map<string, Response>();
  /** 다음 파일 접수는 서버가 처리한 뒤 답이 도중에 사라진다(응답 유실). */
  loseResponseOnce = false;
  /** 이 이름의 파일은 접수 때 암호 PDF로 거절된다. */
  encrypted = new Set<string>();
  /** 서버가 받은 파일 접수 수(키 재생은 세지 않는다). */
  accepted: string[] = [];
  nextJob = 1;
  /** 접근 판정 시험용 멤버. */
  members = [
    { id: "7", display_name: "김서연", role: "ADMIN" },
    { id: "21", display_name: "이영업", role: "MEMBER" },
    { id: "22", display_name: "박구매", role: "MEMBER" },
  ];
  /** 판정 결과를 이 값으로 정한다(시험이 정함). */
  verdicts = new Map<string, { allowed: boolean; reasons: [boolean, boolean, boolean, boolean] }>();
}

const REASONS = ["MEMBERSHIP", "DEPARTMENT", "DELETED", "ACTIVE_VERSION"] as const;

function ensureFolder(server: FakeServer, parent: string, name: string): string {
  const existing = server.folders.find((folder) => folder.parent === parent && folder.name === name);
  if (existing) return existing.id;
  const created: FakeFolder = { id: `new-${server.nextId++}`, parent, name, createdBy: server.userId };
  server.folders.push(created);
  return created.id;
}

function stageOf(doc: FakeDoc, state: UploadState): string {
  if (doc.lifecycle === "UPLOAD_PENDING") return (doc as FakeDoc & { expired?: boolean }).expired ? "UPLOAD_EXPIRED" : "UPLOAD_PENDING";
  void state;
  return doc.target_job?.status ?? "READY";
}

function summary(server: FakeServer, batch: FakeBatch) {
  const docs = batch.documentIds.map((id) => server.documents.find((doc) => doc.id === id)).filter((doc): doc is FakeDoc => Boolean(doc));
  return {
    id: batch.id,
    status: batch.status,
    created_at: batch.createdAt,
    folders: [],
    files: docs.map((doc) => ({
      document_id: doc.id,
      title: doc.title,
      stage: stageOf(doc, server.upload),
      failure: doc.target_job?.status === "FAILED" ? (doc.target_job.failure ?? null) : null,
    })),
    skipped: batch.skipped,
  };
}

export function detail(server: FakeServer, doc: FakeDoc) {
  const folder = server.folders.find((item) => item.id === doc.folder_id);
  return {
    id: doc.id,
    title: doc.title,
    format: doc.format,
    lifecycle: doc.lifecycle,
    pending_expires_at: null,
    folder: { id: doc.folder_id, name: folder?.name ?? null },
    visibility: doc.visibility ?? { type: "ORG", departments: [] },
    editing_by: doc.editing_by ?? null,
    active_version: doc.active_version ? { id: `v-${doc.id}`, activated_at: null, ...doc.active_version } : null,
    target_job: doc.target_job ?? null,
    updated_at: doc.updated_at,
  };
}

function newJob(server: FakeServer, doc: FakeDoc, kind: string) {
  const versionNo = (doc.target_job?.version_no ?? doc.active_version?.version_no ?? 0) + 1;
  doc.target_job = { id: `job-${server.upload.nextJob++}`, status: "QUEUED", version_no: versionNo, failure: null, ...({ kind } as object) };
  doc.updated_at = "2026-12-12T01:00:00Z";
  return { ...detail(server, doc), job: doc.target_job, version: { id: "v", version_no: versionNo } };
}

/** 문서 한 건의 작업을 한 걸음 진행한다: 대기 -> 처리 중 -> 완료 또는 실패(failTitles). */
export function advanceJobs(server: FakeServer) {
  for (const doc of server.documents) {
    const job = doc.target_job;
    if (!job) continue;
    if (job.status === "QUEUED") job.status = "RUNNING";
    else if (job.status === "RUNNING") {
      const failure = server.upload.failTitles.get(doc.title);
      if (failure) {
        job.status = "FAILED";
        job.failure = failure;
      } else {
        job.status = "READY";
        doc.active_version = { version_no: job.version_no };
      }
    }
  }
}

/** 업로드 관련 경로를 처리한다. 해당하지 않으면 null. */
export function handleUploadRoutes(server: FakeServer, method: string, path: string, params: URLSearchParams, body: unknown, key: string | null): Response | "network" | null {
  const state = server.upload;
  const batchId = /\/upload-batches\/([^/]+)\//.exec(path)?.[1];
  const documentId = /\/documents\/([^/]+)\//.exec(path)?.[1];

  if (path.includes("/access-check/")) {
    if (server.role !== "ADMIN") return problem(403, "ROLE_REQUIRED");
    if (path.endsWith("/access-check/users/")) {
      const q = params.get("q");
      const results = state.members.filter((member) => !q || member.display_name.includes(q));
      return json({ count: results.length, next: null, previous: null, results });
    }
    if (path.endsWith("/access-check/documents/")) {
      const q = params.get("q");
      const results = server.documents.filter((doc) => doc.lifecycle !== "DRAFT" && (!q || doc.title.includes(q))).map((doc) => ({ id: doc.id, title: doc.title }));
      return json({ count: results.length, next: null, previous: null, results });
    }
    const user = state.members.find((member) => member.id === params.get("user_id"));
    const doc = server.documents.find((item) => item.id === params.get("document_id"));
    if (!user || !doc) return problem(404, "NOT_FOUND");
    const verdict = state.verdicts.get(`${user.id}:${doc.id}`) ?? { allowed: true, reasons: [true, true, true, true] as [boolean, boolean, boolean, boolean] };
    return json({
      user: { id: user.id, display_name: user.display_name },
      document: { id: doc.id, title: doc.title },
      allowed: verdict.allowed,
      reasons: REASONS.map((code, index) => ({ code, passed: verdict.reasons[index] })),
      decided_at: "2026-12-12T01:31:00Z",
    });
  }

  if (path.endsWith("/upload-batches/") && method === "POST") {
    if (server.role !== "ADMIN") return problem(403, "ROLE_REQUIRED");
    const request = body as { target_folder_id: string; scope: unknown; items: { relative_path: string; size: number }[] };
    if (request.items.length > BATCH_MAX_FILES) return problem(413, "LIMIT_EXCEEDED", { limit_kind: "BATCH_FILES", next_action: "REPLACE_FILE" });
    if (server.scopeRefusal) return problem(403, "SCOPE_NOT_ALLOWED");
    const batch: FakeBatch = { id: `batch-${state.batches.length + 1}`, status: "OPEN", createdAt: "2026-12-12T00:00:00Z", skipped: [], documentIds: [] };
    const created: { id: string; relative_path: string; title: string; folder_id: string }[] = [];
    for (const item of request.items) {
      const parts = item.relative_path.split("/");
      const title = parts.at(-1)!;
      const limit = LIMITS[extensionOf(title)];
      if (!limit || item.size === 0) batch.skipped.push({ relative_path: item.relative_path, reason: "FILE_UNSUPPORTED_TYPE" });
      else if (item.size > limit.max) batch.skipped.push({ relative_path: item.relative_path, reason: "FILE_TOO_LARGE" });
      else {
        let folderId = request.target_folder_id;
        for (const name of parts.slice(0, -1)) folderId = ensureFolder(server, folderId, name);
        const doc: FakeDoc = {
          id: `doc-${server.nextId++}`,
          title,
          format: limit.format,
          folder_id: folderId,
          updated_at: "2026-12-12T00:00:00Z",
          lifecycle: "UPLOAD_PENDING",
          visibility: { type: (request.scope as { visibility: string }).visibility === "ORG" ? "ORG" : "DEPARTMENTS", departments: [] },
          active_version: null,
          target_job: null,
        };
        server.documents.push(doc);
        batch.documentIds.push(doc.id);
        created.push({ id: doc.id, relative_path: item.relative_path, title, folder_id: folderId });
      }
    }
    state.batches.push(batch);
    return json({ id: batch.id, status: batch.status, created_at: batch.createdAt, documents: created, skipped: batch.skipped }, 201);
  }
  if (batchId) {
    const batch = state.batches.find((item) => item.id === batchId);
    if (!batch || server.role !== "ADMIN") return problem(404, "NOT_FOUND");
    if (path.endsWith("/cancel/")) {
      batch.status = "CANCELLED";
      server.documents = server.documents.filter((doc) => !(batch.documentIds.includes(doc.id) && doc.lifecycle === "UPLOAD_PENDING"));
      return json(summary(server, batch));
    }
    return json(summary(server, batch));
  }

  if (documentId) {
    const doc = server.documents.find((item) => item.id === documentId);
    if (server.role !== "ADMIN") return problem(403, "ROLE_REQUIRED");
    if (!doc || doc.can_manage === false) return problem(404, "NOT_FOUND");
    if (path.endsWith("/file/") || path.endsWith("/versions/")) {
      const replace = path.endsWith("/versions/");
      const file = (body as FormData).get("file") as File;
      const replay = key ? state.processed.get(`${doc.id}:${key}`) : undefined;
      if (replay) return replay.clone();
      if (replace ? doc.lifecycle !== "READY" : doc.lifecycle !== "UPLOAD_PENDING") return problem(409, "DOCUMENT_STATE_CONFLICT");
      const limit = LIMITS[extensionOf(file.name)];
      if (file.size === 0 || !limit) return problem(415, "FILE_UNSUPPORTED_TYPE", { next_action: "REPLACE_FILE" });
      if (file.size > limit.max) return problem(413, limit.format === "pdf" ? "PDF_TOO_LARGE" : "FILE_TOO_LARGE", { next_action: "REPLACE_FILE" });
      if (limit.format !== doc.format) return problem(422, "FORMAT_MISMATCH", { next_action: "REPLACE_FILE" });
      if (state.encrypted.has(file.name)) return problem(422, "PDF_ENCRYPTED", { next_action: "REPLACE_FILE" });
      if (!replace) doc.lifecycle = "READY";
      state.accepted.push(doc.id);
      const answer = json(newJob(server, doc, replace ? "REPLACE" : "INITIAL"), 202);
      if (key) state.processed.set(`${doc.id}:${key}`, answer.clone());
      if (state.loseResponseOnce) {
        state.loseResponseOnce = false;
        return "network";
      }
      return answer;
    }
    if (path.endsWith("/reindex/")) {
      if (!doc.active_version) return problem(409, "DOCUMENT_STATE_CONFLICT");
      return json(newJob(server, doc, "REINDEX"), 202);
    }
    if (method === "DELETE") {
      if (doc.lifecycle !== "READY") return problem(409, "DOCUMENT_STATE_CONFLICT");
      server.documents = server.documents.filter((item) => item !== doc);
      return json({ id: doc.id, deleted_at: "2026-12-12T01:00:00Z" });
    }
    if (method === "GET") return json(detail(server, doc));
  }

  const jobId = /\/jobs\/([^/]+)\/retry\//.exec(path)?.[1];
  if (jobId && method === "POST") {
    if (server.role !== "ADMIN") return problem(403, "ROLE_REQUIRED");
    const doc = server.documents.find((item) => item.target_job?.id === jobId);
    if (!doc) return problem(404, "NOT_FOUND");
    if (doc.target_job?.failure?.next_action === "REPLACE_FILE") return problem(409, "JOB_NOT_RETRYABLE", { next_action: "REPLACE_FILE" });
    return json(newJob(server, doc, "RETRY"), 202);
  }
  return null;
}
