import { describe, expect, it } from "vitest";
import type { FileStage } from "@/lib/api/uploads";
import { trayView } from "./tray-state";
import type { RowSend, UploadBatch, UploadRow } from "./upload-manager";

function row(stage: FileStage, send: RowSend = "idle", extra: Partial<UploadRow> = {}): UploadRow {
  return { documentId: `d${Math.random()}`, title: "a.pdf", relativePath: null, size: null, stage, failure: null, send, progress: 0, sendError: null, hasFile: false, ...extra };
}
function batch(rows: UploadRow[], extra: Partial<UploadBatch> = {}): UploadBatch {
  return { id: "b", label: "자료", targetFolderId: "f", total: rows.length, status: "OPEN", createdAt: "", rows, skipped: [], cancelling: false, loadFailed: false, ...extra };
}

describe("trayView", () => {
  it("is sending while any file waits for or is on the wire, counting sent files out of the total", () => {
    const view = trayView(batch([row("READY"), row("QUEUED"), row("UPLOAD_PENDING", "sending"), row("UPLOAD_PENDING", "queued")]));
    expect(view.phase).toBe("sending");
    expect(view.title).toBe("올리는 중");
    expect(view.sent).toBe(2);
    expect(view.remaining).toBe(2);
    expect(view.count).toBe(2);
    expect(view.percent).toBe(50);
  });

  it("is indexing once nothing is left to send but jobs are running, counting finished files", () => {
    const view = trayView(batch([row("READY"), row("READY"), row("RUNNING"), row("QUEUED")]));
    expect(view.phase).toBe("indexing");
    expect(view.title).toBe("올리는 중");
    expect(view.done).toBe(2);
    expect(view.inProgress).toBe(2);
    expect(view.count).toBe(2);
  });

  it("is a result when everything is settled and splits finished, failed, waiting and not-arrived files", () => {
    const view = trayView(
      batch([
        row("READY"),
        row("FAILED", "idle", { failure: { code: "PDF_ENCRYPTED", message: "", next_action: "REPLACE_FILE" } }),
        row("UPLOAD_PENDING", "failed", { hasFile: true }),
        row("UPLOAD_PENDING"),
        row("UPLOAD_EXPIRED"),
      ]),
    );
    expect(view.phase).toBe("settled");
    expect(view.title).toBe("올리기 결과");
    expect(view.done).toBe(1);
    expect(view.failedJobs).toHaveLength(1);
    expect(view.sendFailed).toHaveLength(1);
    expect(view.waiting).toHaveLength(1);
    expect(view.expired).toHaveLength(1);
    expect(view.canResend).toBe(true);
  });

  it("offers no resend when the failed file is gone from memory (after a refresh)", () => {
    const view = trayView(batch([row("UPLOAD_PENDING", "failed", { hasFile: false })]));
    expect(view.canResend).toBe(false);
  });

  it("reports a cancelled batch with how many went up and how many did not", () => {
    const view = trayView(batch([row("QUEUED"), row("READY"), row("READY")], { status: "CANCELLED", total: 7 }));
    expect(view.phase).toBe("cancelled");
    expect(view.title).toBe("올리기 결과");
    expect(view.sent).toBe(3);
    expect(view.notUploaded).toBe(4);
  });

  it("is all done when every accepted file is ready", () => {
    const view = trayView(batch([row("READY"), row("READY")]));
    expect(view.allDone).toBe(true);
    expect(view.percent).toBe(100);
  });

  it("treats a batch with only skipped files as a finished result with nothing to send", () => {
    const view = trayView(batch([], { skipped: [{ relative_path: "a.hwp", reason: "FILE_UNSUPPORTED_TYPE" }] }));
    expect(view.phase).toBe("settled");
    expect(view.allDone).toBe(false);
    expect(view.percent).toBe(0);
  });

  it("is cancelling-sending while the cancel request is on its way", () => {
    const view = trayView(batch([row("UPLOAD_PENDING"), row("READY")], { cancelling: true }));
    expect(view.phase).toBe("sending");
    expect(view.cancelling).toBe(true);
  });
});
