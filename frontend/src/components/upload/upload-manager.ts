import { ApiError } from "@/lib/api/client";
import type { JobFailure } from "@/lib/api/failure-types";
import { fetchDocument } from "@/lib/api/documents";
import { WriteIntent } from "@/lib/api/idempotency";
import type { FolderScope } from "@/lib/api/library";
import {
  cancelUploadBatch,
  createUploadBatch,
  fetchUploadBatch,
  sendDocumentFile,
  type BatchSummary,
  type CreatedBatch,
  type FileStage,
  type NewBatch,
  type SendOptions,
  type SkippedFile,
} from "@/lib/api/uploads";
import type { PickedFile } from "./collect";
import type { UploadPlan } from "./plan";

// 올리기 전송과 묶음 상태(DR36, DR43). 화면과 무관한 순수 클래스다: 파일은 하나씩 보내고(전송 큐), 묶음 요약을 5초마다 읽어 합치고,
// 새로고침해도 묶음 id를 저장소에서 읽어 서버 요약으로 트레이를 복구한다. File 객체는 메모리에만 있다(새로고침하면 사라지므로 "파일 대기"가 된다).

export type UploadApi = {
  createBatch: (orgId: string, batch: NewBatch, key: string) => Promise<CreatedBatch>;
  fetchBatch: (orgId: string, batchId: string, signal?: AbortSignal) => Promise<BatchSummary>;
  cancelBatch: (orgId: string, batchId: string, key: string) => Promise<BatchSummary>;
  sendFile: (orgId: string, documentId: string, file: File, key: string, options?: SendOptions) => Promise<unknown>;
  /** 묶음 없이 채운 문서 하나의 단계를 읽는다. */
  fetchDocument: (orgId: string, documentId: string) => Promise<{ stage: FileStage; failure: JobFailure | null; title: string }>;
};

export const defaultUploadApi: UploadApi = {
  createBatch: createUploadBatch,
  fetchBatch: fetchUploadBatch,
  cancelBatch: cancelUploadBatch,
  sendFile: sendDocumentFile,
  async fetchDocument(orgId, documentId) {
    const document = await fetchDocument(orgId, documentId);
    const job = document.target_job;
    const stage: FileStage = document.lifecycle === "UPLOAD_PENDING" ? "UPLOAD_PENDING" : (job?.status ?? "READY");
    return { stage, failure: job?.failure ?? null, title: document.title };
  },
};

type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** 파일 하나의 보내기 상태. idle은 지금 보내는 중이 아니다(보냈거나, 아직 보낼 수 없다). */
export type RowSend = "idle" | "queued" | "sending" | "failed";
export type UploadRow = {
  documentId: string;
  title: string;
  /** 이 화면에서 시작한 묶음만 안다. 새로고침 뒤에는 null. */
  relativePath: string | null;
  size: number | null;
  stage: FileStage;
  failure: JobFailure | null;
  send: RowSend;
  progress: number;
  /** 보내기가 실패한 이유(ApiError 또는 NetworkError). */
  sendError: unknown;
  /** 이 화면이 File 객체를 들고 있는가(없으면 다시 보낼 수 없고 [파일 채우기]로 고른다). */
  hasFile: boolean;
};
export type UploadBatch = {
  id: string;
  label: string;
  targetFolderId: string;
  /** 올리려던 파일 수(건너뛴 것 제외). 취소 뒤 서버가 대기 문서를 지워도 남은 수를 센다. */
  total: number;
  status: "OPEN" | "CANCELLED";
  createdAt: string;
  rows: UploadRow[];
  skipped: SkippedFile[];
  /** 취소를 서버에 보내는 중. */
  cancelling: boolean;
  /** 서버 요약을 읽지 못했다(새로고침 복구나 조회가 실패). */
  loadFailed: boolean;
  /** [파일 채우기]로 문서 하나만 올린 트레이(서버 묶음이 아니고 새로고침 복구 대상도 아니다). */
  standalone?: boolean;
};

type Stored = { id: string; label: string; targetFolderId: string; total: number };
type StartRequest = { folder: { id: string; name: string }; plan: UploadPlan; scope: FolderScope };

const storageKey = (orgId: string, userId: string) => `kh.upload-batches.${orgId}.${userId}`;
const isLiveStage = (stage: FileStage) => stage === "QUEUED" || stage === "RUNNING";
const rowLive = (row: UploadRow) => isLiveStage(row.stage) || row.send === "queued" || row.send === "sending";

/** 5초 조회가 필요한 묶음이 있는가: 색인 중이거나 보내는 중인 파일, 요약을 못 읽은 묶음. */
export const anyLive = (batches: readonly UploadBatch[]) => batches.some((batch) => batch.loadFailed || batch.rows.some(rowLive));

function rowFromServer(file: BatchSummary["files"][number]): UploadRow {
  return { documentId: file.document_id, title: file.title, relativePath: null, size: null, stage: file.stage, failure: file.failure, send: "idle", progress: 0, sendError: null, hasFile: false };
}

export class UploadManager {
  private readonly orgId: string;
  private readonly userId: string;
  private readonly api: UploadApi;
  private readonly storage: StorageLike | null;
  private batches: UploadBatch[] = [];
  private snapshot: readonly UploadBatch[] = [];
  private readonly files = new Map<string, File>();
  private readonly intents = new Map<string, WriteIntent>();
  private readonly startIntent = new WriteIntent();
  private readonly cancelIntent = new WriteIntent();
  private readonly listeners = new Set<() => void>();
  private pumping: Promise<void> | null = null;
  private restoring: Promise<void> | null = null;
  private disposed = false;
  private readonly abort = new AbortController();
  private current: { batchId: string; done: Promise<void> } | null = null;

  constructor(options: { orgId: string; userId: string; api?: UploadApi; storage?: StorageLike | null }) {
    this.orgId = options.orgId;
    this.userId = options.userId;
    this.api = options.api ?? defaultUploadApi;
    this.storage = options.storage === undefined ? (typeof sessionStorage === "undefined" ? null : sessionStorage) : options.storage;
  }

  // ---- 구독 ----
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  getSnapshot = (): readonly UploadBatch[] => this.snapshot;

  private emit() {
    this.snapshot = this.batches.map((batch) => ({ ...batch, rows: batch.rows.map((row) => ({ ...row })), skipped: [...batch.skipped] }));
    for (const listener of this.listeners) listener();
  }

  private persist() {
    if (!this.storage) return;
    const stored: Stored[] = this.batches.filter((batch) => !batch.standalone).map(({ id, label, targetFolderId, total }) => ({ id, label, targetFolderId, total }));
    try {
      this.storage.setItem(storageKey(this.orgId, this.userId), JSON.stringify(stored));
    } catch {
      // 저장소가 막혀 있어도 이 화면의 전송은 계속된다(새로고침 복구만 안 된다).
    }
  }

  private find(batchId: string) {
    return this.batches.find((batch) => batch.id === batchId);
  }

  // ---- 시작 ----
  /** 묶음을 만들고 파일을 큐에 넣는다. 서버가 거절하면 던지고 트레이를 만들지 않는다. 같은 요청의 다시 시도는 키를 이어 쓴다. */
  async start(request: StartRequest): Promise<void> {
    const { folder, plan, scope } = request;
    const body: NewBatch = { targetFolderId: folder.id, scope, items: plan.items };
    const created = await this.startIntent.run(JSON.stringify([folder.id, scope, plan.items]), (key) => this.api.createBatch(this.orgId, body, key));

    const unused = [...plan.accepted];
    const rows: UploadRow[] = created.documents.map((document) => {
      const at = unused.findIndex((item) => item.relativePath === document.relative_path);
      const picked: PickedFile | undefined = at >= 0 ? unused.splice(at, 1)[0] : undefined;
      if (picked) this.files.set(document.id, picked.file);
      return {
        documentId: document.id,
        title: document.title,
        relativePath: document.relative_path,
        size: picked?.file.size ?? null,
        stage: "UPLOAD_PENDING",
        failure: null,
        send: picked ? "queued" : "idle",
        progress: 0,
        sendError: null,
        hasFile: Boolean(picked),
      };
    });
    this.batches.push({
      id: created.id,
      label: plan.label,
      targetFolderId: folder.id,
      total: rows.length,
      status: created.status,
      createdAt: created.created_at,
      rows,
      skipped: created.skipped,
      cancelling: false,
      loadFailed: false,
    });
    this.persist();
    this.emit();
    this.pump();
  }

  // ---- 전송 큐 ----
  private pump() {
    if (this.pumping) return;
    this.pumping = this.drain().finally(() => {
      this.pumping = null;
      if (this.nextQueued()) this.pump();
    });
  }

  /** 큐가 빌 때까지 기다린다(시험과 취소가 쓴다). */
  async whenIdle(): Promise<void> {
    while (this.pumping) await this.pumping;
  }

  /** 화면 틀이 사라졌다(조직 전환, 로그아웃). 큐를 멈추고 보내는 중인 요청을 끊는다. 서버의 파일 대기 문서는 "파일 대기"로 남는다(DR36). */
  dispose() {
    this.disposed = true;
    this.abort.abort();
    this.listeners.clear();
  }

  private nextQueued(): { batch: UploadBatch; row: UploadRow } | null {
    if (this.disposed) return null;
    for (const batch of this.batches) {
      if (batch.cancelling) continue;
      const row = batch.rows.find((candidate) => candidate.send === "queued");
      if (row) return { batch, row };
    }
    return null;
  }

  private async drain() {
    for (let next = this.nextQueued(); next; next = this.nextQueued()) {
      const done = this.sendOne(next.row);
      this.current = { batchId: next.batch.id, done };
      await done;
      this.current = null;
    }
  }

  private async sendOne(row: UploadRow) {
    const file = this.files.get(row.documentId);
    if (!file) {
      row.send = "idle";
      row.hasFile = false;
      this.emit();
      return;
    }
    row.send = "sending";
    row.progress = 0;
    this.emit();
    let intent = this.intents.get(row.documentId);
    if (!intent) this.intents.set(row.documentId, (intent = new WriteIntent()));
    try {
      await intent.run(`${file.name}:${file.size}:${file.lastModified}`, (key) =>
        this.api.sendFile(this.orgId, row.documentId, file, key, {
          onProgress: (fraction) => {
            row.progress = fraction;
            this.emit();
          },
          signal: this.abort.signal,
        }),
      );
      row.send = "idle";
      row.stage = "QUEUED";
      row.sendError = null;
      row.progress = 1;
      this.files.delete(row.documentId);
      row.hasFile = false;
    } catch (error) {
      row.send = "failed";
      row.sendError = error;
    }
    this.emit();
  }

  /** 보내기에 실패한 파일 중 File이 남은 것을 다시 큐에 넣는다([실패한 파일 다시 보내기]). */
  resendFailed(batchId: string) {
    const batch = this.find(batchId);
    if (!batch) return;
    for (const row of batch.rows) {
      if (row.send === "failed" && this.files.has(row.documentId)) {
        row.send = "queued";
        row.sendError = null;
      }
    }
    this.emit();
    this.pump();
  }

  /** 파일 대기 문서에 사용자가 고른 파일을 보낸다([파일 채우기]). 이미 있는 행이 없으면 새로 만들지 않는다. */
  fill(batchId: string, documentId: string, file: File) {
    const row = this.find(batchId)?.rows.find((candidate) => candidate.documentId === documentId);
    if (!row) return;
    this.files.set(documentId, file);
    row.hasFile = true;
    row.send = "queued";
    row.sendError = null;
    this.emit();
    this.pump();
  }

  /** [남은 전송 취소]: 지금 보내는 파일은 끝나기를 기다리고, 남은 파일은 보내지 않고 서버에 취소를 알린다. */
  async cancelRemaining(batchId: string): Promise<void> {
    const batch = this.find(batchId);
    // [파일 채우기]의 한 줄 트레이는 서버 묶음이 아니다. 취소할 것이 없다(트레이도 단추를 보이지 않는다).
    if (!batch || batch.standalone) return;
    batch.cancelling = true;
    for (const row of batch.rows) if (row.send === "queued") row.send = "idle";
    this.emit();
    if (this.current?.batchId === batchId) await this.current.done;
    try {
      const summary = await this.cancelIntent.run(batchId, (key) => this.api.cancelBatch(this.orgId, batchId, key));
      batch.cancelling = false;
      this.merge(batch, summary);
    } catch (error) {
      batch.cancelling = false;
      this.emit();
      throw error;
    }
  }

  dismiss(batchId: string) {
    this.batches = this.batches.filter((batch) => batch.id !== batchId);
    this.persist();
    this.emit();
  }

  // ---- 서버 요약 ----
  private merge(batch: UploadBatch, summary: BatchSummary) {
    const known = new Map(batch.rows.map((row) => [row.documentId, row]));
    const order = new Map(batch.rows.map((row, index) => [row.documentId, index]));
    const merged = summary.files.map((file) => {
      const previous = known.get(file.document_id);
      const row = previous ?? rowFromServer(file);
      row.title = file.title;
      row.stage = file.stage;
      row.failure = file.failure;
      if (file.stage !== "UPLOAD_PENDING" && row.send !== "sending") {
        // 서버가 파일을 받았다(응답을 잃은 전송 포함). 더 보낼 것이 없다.
        row.send = "idle";
        row.sendError = null;
        this.files.delete(row.documentId);
        row.hasFile = false;
      }
      return row;
    });
    merged.sort((a, b) => (order.get(a.documentId) ?? Infinity) - (order.get(b.documentId) ?? Infinity));
    batch.rows = merged;
    batch.status = summary.status;
    batch.skipped = summary.skipped;
    batch.loadFailed = false;
    this.emit();
  }

  isActive(): boolean {
    return anyLive(this.batches);
  }

  async poll(): Promise<void> {
    if (this.disposed) return;
    const targets = this.batches.filter((batch) => batch.loadFailed || batch.rows.some(rowLive));
    await Promise.all(
      targets.map(async (batch) => {
        try {
          if (batch.standalone) await this.mergeDocument(batch);
          else this.merge(batch, await this.api.fetchBatch(this.orgId, batch.id));
        } catch {
          // 이번 조회만 실패했다. 보이던 상태를 그대로 두고 다음 5초에 다시 읽는다.
        }
      }),
    );
  }

  private async mergeDocument(batch: UploadBatch) {
    const row = batch.rows[0];
    if (!row) return;
    const found = await this.api.fetchDocument(this.orgId, row.documentId);
    row.stage = found.stage;
    row.failure = found.failure;
    if (found.stage !== "UPLOAD_PENDING" && row.send !== "sending") {
      row.send = "idle";
      row.sendError = null;
    }
    this.emit();
  }

  /**
   * [파일 채우기](세부 확정 17): 이미 트레이에 있는 문서면 그 행을 채우고, 아니면 이 문서만의 한 줄 트레이를 더한다.
   * 형식 검사는 부르는 쪽이 한다(여기는 보내기만 한다).
   */
  fillDocument(document: { id: string; title: string; folderId: string }, file: File) {
    const owner = this.batches.find((batch) => batch.rows.some((row) => row.documentId === document.id));
    if (owner) {
      this.fill(owner.id, document.id, file);
      return;
    }
    this.files.set(document.id, file);
    this.batches.push({
      id: `fill:${document.id}`,
      label: document.title,
      targetFolderId: document.folderId,
      total: 1,
      status: "OPEN",
      createdAt: "",
      rows: [
        { documentId: document.id, title: document.title, relativePath: null, size: file.size, stage: "UPLOAD_PENDING", failure: null, send: "queued", progress: 0, sendError: null, hasFile: true },
      ],
      skipped: [],
      cancelling: false,
      loadFailed: false,
      standalone: true,
    });
    this.emit();
    this.pump();
  }

  /** 새로고침 복구(DR36): 저장소의 묶음 id마다 서버 요약으로 트레이를 만든다. 서버가 모르는 묶음은 잊는다. */
  restore(): Promise<void> {
    // 겹쳐 불러도(StrictMode가 효과를 두 번 돌린다) 한 번만 읽는다.
    if (!this.restoring) this.restoring = this.restoreOnce().finally(() => (this.restoring = null));
    return this.restoring;
  }

  private async restoreOnce(): Promise<void> {
    if (!this.storage) return;
    let stored: Stored[] = [];
    try {
      const parsed: unknown = JSON.parse(this.storage.getItem(storageKey(this.orgId, this.userId)) ?? "[]");
      if (Array.isArray(parsed)) stored = parsed.filter((item): item is Stored => typeof item?.id === "string");
    } catch {
      stored = [];
    }
    const restored: UploadBatch[] = [];
    for (const entry of stored) {
      if (this.find(entry.id)) continue;
      const batch: UploadBatch = { id: entry.id, label: entry.label, targetFolderId: entry.targetFolderId, total: entry.total, status: "OPEN", createdAt: "", rows: [], skipped: [], cancelling: false, loadFailed: false };
      try {
        const summary = await this.api.fetchBatch(this.orgId, entry.id);
        batch.createdAt = summary.created_at;
        this.merge(batch, summary);
        restored.push(batch);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) continue;
        batch.loadFailed = true;
        restored.push(batch);
      }
    }
    // 읽는 사이 같은 묶음이 더해졌으면(새 올리기) 그쪽을 남긴다.
    this.batches = [...restored.filter((batch) => !this.find(batch.id)), ...this.batches];
    this.persist();
    this.emit();
  }
}
