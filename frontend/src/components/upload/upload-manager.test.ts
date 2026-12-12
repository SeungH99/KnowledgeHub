import { beforeEach, describe, expect, it } from "vitest";
import { ApiError, NetworkError } from "@/lib/api/client";
import type { BatchSummary, CreatedBatch, FileStage } from "@/lib/api/uploads";
import { planUpload } from "./plan";
import { UploadManager, type UploadApi } from "./upload-manager";

const MIB = 1024 * 1024;
const FORMATS = [
  { format: "pdf", extensions: [".pdf"], max_bytes: 25 * MIB },
  { format: "md", extensions: [".md"], max_bytes: 2 * MIB },
];
const SCOPE = { visibility: "ORG" as const, department_ids: [] };

function pick(relativePath: string, size = 10) {
  const file = new File([], relativePath.split("/").at(-1)!);
  Object.defineProperty(file, "size", { value: size });
  return { relativePath, file };
}
const problem = (status: number, code: string) => new ApiError(status, { status, code });

/** 서버 흉내: 묶음 하나, 문서마다 단계. 보낸 파일은 sendLog에 남는다. */
class FakeApi implements UploadApi {
  stages = new Map<string, FileStage>();
  failures = new Map<string, { code: string; message: string; next_action: "REPLACE_FILE" | "RETRY" | "CONTACT_OPERATOR" }>();
  titles = new Map<string, string>();
  batchStatus: "OPEN" | "CANCELLED" = "OPEN";
  skipped: BatchSummary["skipped"] = [];
  created: { key: string; items: { relative_path: string; size: number }[] }[] = [];
  sendLog: { documentId: string; key: string; name: string }[] = [];
  concurrent = 0;
  maxConcurrent = 0;
  sendBehaviour: (documentId: string, attempt: number) => "ok" | Error = () => "ok";
  attempts = new Map<string, number>();
  gates = new Map<string, Promise<void>>();
  cancelCalls = 0;
  createFails: Error | null = null;
  fetchFails: Error | null = null;
  private serial = 0;

  async createBatch(_orgId: string, batch: { items: { relative_path: string; size: number }[] }, key: string): Promise<CreatedBatch> {
    this.created.push({ key, items: batch.items });
    if (this.createFails) throw this.createFails;
    const documents: CreatedBatch["documents"] = [];
    for (const item of batch.items) {
      const ext = item.relative_path.slice(item.relative_path.lastIndexOf("."));
      if (![".pdf", ".md"].includes(ext)) {
        this.skipped.push({ relative_path: item.relative_path, reason: "FILE_UNSUPPORTED_TYPE" });
        continue;
      }
      this.serial += 1;
      const id = `doc-${this.serial}`;
      this.stages.set(id, "UPLOAD_PENDING");
      this.titles.set(id, item.relative_path.split("/").at(-1)!);
      documents.push({ id, relative_path: item.relative_path, title: item.relative_path.split("/").at(-1)!, folder_id: "f" });
    }
    return { id: "batch-1", status: "OPEN", created_at: "2026-12-12T00:00:00Z", documents, skipped: this.skipped };
  }

  async fetchBatch(): Promise<BatchSummary> {
    if (this.fetchFails) throw this.fetchFails;
    const files = [...this.stages.entries()]
      .filter(([, stage]) => this.batchStatus !== "CANCELLED" || stage !== "UPLOAD_PENDING")
      .map(([id, stage]) => ({ document_id: id, title: this.titles.get(id)!, stage, failure: this.failures.get(id) ?? null }));
    return { id: "batch-1", status: this.batchStatus, created_at: "2026-12-12T00:00:00Z", folders: [], files, skipped: this.skipped };
  }

  async fetchDocument(_orgId: string, documentId: string) {
    const stage = this.stages.get(documentId) ?? "UPLOAD_PENDING";
    return { stage, failure: this.failures.get(documentId) ?? null, title: this.titles.get(documentId) ?? "x.pdf" };
  }

  async cancelBatch(): Promise<BatchSummary> {
    this.cancelCalls += 1;
    this.batchStatus = "CANCELLED";
    return this.fetchBatch();
  }

  async sendFile(_orgId: string, documentId: string, file: File, key: string, options: { onProgress?: (fraction: number) => void } = {}) {
    this.concurrent += 1;
    this.maxConcurrent = Math.max(this.maxConcurrent, this.concurrent);
    this.sendLog.push({ documentId, key, name: file.name });
    const attempt = (this.attempts.get(documentId) ?? 0) + 1;
    this.attempts.set(documentId, attempt);
    try {
      options.onProgress?.(0.5);
      await this.gates.get(documentId);
      const outcome = this.sendBehaviour(documentId, attempt);
      if (outcome !== "ok") throw outcome;
      this.stages.set(documentId, "QUEUED");
    } finally {
      this.concurrent -= 1;
    }
  }
}

const memoryStorage = () => {
  const data = new Map<string, string>();
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    removeItem: (key: string) => void data.delete(key),
    data,
  };
};

let api: FakeApi;
let storage: ReturnType<typeof memoryStorage>;

function manager() {
  return new UploadManager({ orgId: "org", userId: "7", api, storage });
}
const FOLDER = { id: "f", name: "구매 규정" };
const plan = (...paths: string[]) => planUpload(paths.map((path) => pick(path)), FORMATS, FOLDER.name);
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
async function idle(upload: UploadManager) {
  await upload.whenIdle();
}

beforeEach(() => {
  api = new FakeApi();
  storage = memoryStorage();
});

describe("start", () => {
  it("creates one batch with every picked item and the scope, then sends each accepted file one at a time under its own key", async () => {
    const upload = manager();
    await upload.start({ folder: FOLDER, plan: plan("자료/a.pdf", "자료/b.md", "자료/c.hwp"), scope: SCOPE });
    await idle(upload);

    expect(api.created).toHaveLength(1);
    expect(api.created[0].items.map((item) => item.relative_path)).toEqual(["자료/a.pdf", "자료/b.md", "자료/c.hwp"]);
    expect(api.sendLog.map((entry) => entry.name)).toEqual(["a.pdf", "b.md"]);
    expect(new Set(api.sendLog.map((entry) => entry.key)).size).toBe(2);
    expect(api.maxConcurrent).toBe(1);
    const [batch] = upload.getSnapshot();
    expect(batch.label).toBe("자료");
    expect(batch.total).toBe(2);
    expect(batch.rows.map((row) => row.stage)).toEqual(["QUEUED", "QUEUED"]);
    expect(batch.skipped).toEqual([{ relative_path: "자료/c.hwp", reason: "FILE_UNSUPPORTED_TYPE" }]);
  });

  it("sends files of a second batch only after the first one is finished with the wire", async () => {
    const upload = manager();
    let release!: () => void;
    api.gates.set("doc-1", new Promise<void>((resolve) => (release = resolve)));
    await upload.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    const second = upload.start({ folder: FOLDER, plan: plan("b.pdf"), scope: SCOPE });
    await settle();
    expect(api.sendLog.map((entry) => entry.name)).toEqual(["a.pdf"]);
    release();
    await second;
    await idle(upload);
    expect(api.sendLog.map((entry) => entry.name)).toEqual(["a.pdf", "b.pdf"]);
    expect(api.maxConcurrent).toBe(1);
  });

  it("shows the progress of the file on the wire", async () => {
    const upload = manager();
    let release!: () => void;
    api.gates.set("doc-1", new Promise<void>((resolve) => (release = resolve)));
    await upload.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    await settle();
    const [row] = upload.getSnapshot()[0].rows;
    expect(row.send).toBe("sending");
    expect(row.progress).toBe(0.5);
    release();
    await idle(upload);
  });

  it("rejects without making a tray when the server refuses the batch, and sends nothing", async () => {
    const upload = manager();
    api.createFails = problem(413, "LIMIT_EXCEEDED");
    await expect(upload.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE })).rejects.toMatchObject({ code: "LIMIT_EXCEEDED" });
    expect(upload.getSnapshot()).toEqual([]);
    expect(api.sendLog).toEqual([]);
  });

  it("reuses the batch key when the same request is sent again after a server error, and a new key after a definite refusal", async () => {
    const upload = manager();
    const request = { folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE };
    api.createFails = problem(503, "STORAGE_BUSY");
    await expect(upload.start(request)).rejects.toBeDefined();
    api.createFails = problem(403, "SCOPE_NOT_ALLOWED");
    await expect(upload.start(request)).rejects.toBeDefined();
    api.createFails = problem(400, "INVALID_INPUT");
    await expect(upload.start(request)).rejects.toBeDefined();
    const keys = api.created.map((call) => call.key);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[1]);
  });
});

describe("a file that fails on the wire", () => {
  it("stays failed with its reason, the rest still go, and sending again uses the same key", async () => {
    const upload = manager();
    api.sendBehaviour = (documentId, attempt) => (documentId === "doc-2" && attempt === 1 ? new NetworkError() : "ok");
    await upload.start({ folder: FOLDER, plan: plan("a.pdf", "b.pdf", "c.pdf"), scope: SCOPE });
    await idle(upload);

    let rows = upload.getSnapshot()[0].rows;
    expect(rows.map((row) => row.send)).toEqual(["idle", "failed", "idle"]);
    expect(rows[1].sendError).toBeInstanceOf(NetworkError);
    expect(rows[1].stage).toBe("UPLOAD_PENDING");

    upload.resendFailed("batch-1");
    await idle(upload);

    rows = upload.getSnapshot()[0].rows;
    expect(rows.map((row) => row.stage)).toEqual(["QUEUED", "QUEUED", "QUEUED"]);
    const doc2 = api.sendLog.filter((entry) => entry.documentId === "doc-2");
    expect(doc2).toHaveLength(2);
    expect(doc2[1].key).toBe(doc2[0].key);
    expect(api.sendLog.filter((entry) => entry.documentId !== "doc-2")).toHaveLength(2);
  });

  it("uses a new key after the server definitely refused the file", async () => {
    const upload = manager();
    api.sendBehaviour = (_id, attempt) => (attempt === 1 ? problem(415, "FILE_UNSUPPORTED_TYPE") : "ok");
    await upload.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    await idle(upload);
    upload.resendFailed("batch-1");
    await idle(upload);
    expect(api.sendLog).toHaveLength(2);
    expect(api.sendLog[1].key).not.toBe(api.sendLog[0].key);
  });
});

describe("cancel remaining", () => {
  it("lets the file on the wire finish, never sends the rest, and asks the server to cancel", async () => {
    const upload = manager();
    let release!: () => void;
    api.gates.set("doc-1", new Promise<void>((resolve) => (release = resolve)));
    await upload.start({ folder: FOLDER, plan: plan("a.pdf", "b.pdf", "c.pdf"), scope: SCOPE });
    await settle();

    const cancelling = upload.cancelRemaining("batch-1");
    release();
    await cancelling;
    await idle(upload);

    expect(api.sendLog.map((entry) => entry.name)).toEqual(["a.pdf"]);
    expect(api.cancelCalls).toBe(1);
    const [batch] = upload.getSnapshot();
    expect(batch.status).toBe("CANCELLED");
    expect(batch.rows.map((row) => row.stage)).toEqual(["QUEUED"]);
    expect(batch.total).toBe(3);
  });
});

describe("poll", () => {
  it("takes the server's stages and failure reasons, and stops being active when everything is settled", async () => {
    const upload = manager();
    await upload.start({ folder: FOLDER, plan: plan("a.pdf", "b.pdf"), scope: SCOPE });
    await idle(upload);
    expect(upload.isActive()).toBe(true);

    api.stages.set("doc-1", "READY");
    api.stages.set("doc-2", "FAILED");
    api.failures.set("doc-2", { code: "PDF_ENCRYPTED", message: "x", next_action: "REPLACE_FILE" });
    await upload.poll();

    const rows = upload.getSnapshot()[0].rows;
    expect(rows.map((row) => row.stage)).toEqual(["READY", "FAILED"]);
    expect(rows[1].failure?.code).toBe("PDF_ENCRYPTED");
    expect(upload.isActive()).toBe(false);
  });

  it("does not turn a file still waiting to be sent into a settled one", async () => {
    const upload = manager();
    let release!: () => void;
    api.gates.set("doc-1", new Promise<void>((resolve) => (release = resolve)));
    await upload.start({ folder: FOLDER, plan: plan("a.pdf", "b.pdf"), scope: SCOPE });
    await settle();
    await upload.poll();
    const rows = upload.getSnapshot()[0].rows;
    expect(rows.map((row) => [row.stage, row.send])).toEqual([
      ["UPLOAD_PENDING", "sending"],
      ["UPLOAD_PENDING", "queued"],
    ]);
    expect(upload.isActive()).toBe(true);
    release();
    await idle(upload);
  });

  it("keeps a 24 hour not-arrived file as such", async () => {
    const upload = manager();
    await upload.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    await idle(upload);
    api.stages.set("doc-1", "UPLOAD_EXPIRED");
    await upload.poll();
    expect(upload.getSnapshot()[0].rows[0].stage).toBe("UPLOAD_EXPIRED");
    expect(upload.isActive()).toBe(false);
  });
});

describe("refresh recovery", () => {
  it("rebuilds the tray of an open batch from the server summary, with unsent files as waiting and no way to resend without the file", async () => {
    const first = manager();
    let release!: () => void;
    api.gates.set("doc-2", new Promise<void>((resolve) => (release = resolve)));
    await first.start({ folder: FOLDER, plan: plan("자료/a.pdf", "자료/b.pdf", "자료/c.pdf"), scope: SCOPE });
    await settle();
    expect(api.sendLog.map((entry) => entry.name)).toEqual(["a.pdf", "b.pdf"]);

    // 새로고침: 새 관리자(메모리 없음), 같은 저장소. 전송 중이던 b.pdf는 서버에 닿지 못했다.
    const second = manager();
    await second.restore();

    const [batch] = second.getSnapshot();
    expect(batch.id).toBe("batch-1");
    expect(batch.label).toBe("자료");
    expect(batch.total).toBe(3);
    expect(batch.rows.map((row) => [row.title, row.stage, row.hasFile])).toEqual([
      ["a.pdf", "QUEUED", false],
      ["b.pdf", "UPLOAD_PENDING", false],
      ["c.pdf", "UPLOAD_PENDING", false],
    ]);
    second.resendFailed("batch-1");
    await settle();
    expect(api.sendLog.filter((entry) => entry.name === "c.pdf")).toHaveLength(0);
    release();
  });

  it("fills a waiting file of a restored batch with a chosen file, with a key of its own", async () => {
    const first = manager();
    api.sendBehaviour = () => new NetworkError();
    await first.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    await first.whenIdle();

    api.sendBehaviour = () => "ok";
    const second = manager();
    await second.restore();
    second.fill("batch-1", "doc-1", new File(["x"], "a.pdf"));
    await second.whenIdle();

    expect(second.getSnapshot()[0].rows[0].stage).toBe("QUEUED");
    expect(api.sendLog.at(-1)?.documentId).toBe("doc-1");
  });

  it("forgets a batch the server no longer knows", async () => {
    const first = manager();
    await first.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    await first.whenIdle();
    api.fetchFails = problem(404, "NOT_FOUND");
    const second = manager();
    await second.restore();
    expect(second.getSnapshot()).toEqual([]);
    expect([...storage.data.values()].every((value) => value === "[]")).toBe(true);
  });

  it("keeps a batch it could not read and marks it, so a later poll can try again", async () => {
    const first = manager();
    await first.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    await first.whenIdle();
    api.fetchFails = new NetworkError();
    const second = manager();
    await second.restore();
    expect(second.getSnapshot()[0].loadFailed).toBe(true);
    api.fetchFails = null;
    await second.poll();
    expect(second.getSnapshot()[0].loadFailed).toBe(false);
    expect(second.getSnapshot()[0].rows).toHaveLength(1);
  });

  it("stores the batch ids per organization and user, and drops a dismissed tray", async () => {
    const upload = manager();
    await upload.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    await upload.whenIdle();
    expect([...storage.data.keys()]).toEqual(["kh.upload-batches.org.7"]);
    upload.dismiss("batch-1");
    expect(upload.getSnapshot()).toEqual([]);
    expect(storage.data.get("kh.upload-batches.org.7")).toBe("[]");
  });
});

describe("fillDocument (a waiting file filled from the list)", () => {
  it("adds a one-file tray of its own that is sent, followed by the document, and not remembered across a refresh", async () => {
    const upload = manager();
    api.stages.set("doc-9", "UPLOAD_PENDING");
    api.titles.set("doc-9", "표.pdf");

    upload.fillDocument({ id: "doc-9", title: "표.pdf", folderId: "f" }, new File(["x"], "표.pdf"));
    await upload.whenIdle();

    const [batch] = upload.getSnapshot();
    expect(batch.id).toBe("fill:doc-9");
    expect(batch.label).toBe("표.pdf");
    expect(batch.total).toBe(1);
    expect(batch.rows.map((row) => row.stage)).toEqual(["QUEUED"]);
    expect(api.sendLog).toHaveLength(1);

    api.stages.set("doc-9", "READY");
    await upload.poll();
    expect(upload.getSnapshot()[0].rows[0].stage).toBe("READY");
    expect(upload.isActive()).toBe(false);
    expect(storage.data.get("kh.upload-batches.org.7") ?? "[]").toBe("[]");
  });

  it("has nothing to cancel on the server for a one-file tray: it never calls the cancel route", async () => {
    const upload = manager();
    api.titles.set("doc-9", "표.pdf");
    upload.fillDocument({ id: "doc-9", title: "표.pdf", folderId: "f" }, new File(["x"], "표.pdf"));
    await upload.whenIdle();

    await upload.cancelRemaining("fill:doc-9");

    expect(api.cancelCalls).toBe(0);
    expect(upload.getSnapshot()[0].status).toBe("OPEN");
  });

  it("fills the row of the batch it already belongs to instead of making a second tray", async () => {
    const first = manager();
    api.sendBehaviour = () => new NetworkError();
    await first.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    await first.whenIdle();
    api.sendBehaviour = () => "ok";
    const second = manager();
    await second.restore();

    second.fillDocument({ id: "doc-1", title: "a.pdf", folderId: "f" }, new File(["x"], "a.pdf"));
    await second.whenIdle();

    expect(second.getSnapshot()).toHaveLength(1);
    expect(second.getSnapshot()[0].rows[0].stage).toBe("QUEUED");
  });
});

describe("restore called twice at once (React StrictMode runs the effect twice)", () => {
  it("restores each stored batch once", async () => {
    const first = manager();
    await first.start({ folder: FOLDER, plan: plan("a.pdf"), scope: SCOPE });
    await first.whenIdle();

    const second = manager();
    await Promise.all([second.restore(), second.restore()]);

    expect(second.getSnapshot()).toHaveLength(1);
    expect(second.getSnapshot()[0].rows).toHaveLength(1);
  });
});
