import type { UploadBatch, UploadRow } from "./upload-manager";

// 트레이 상태표(DR36): 전송 중, 색인 중, 완료, 일부 실패, 건너뜀, 취소됨. 묶음 하나의 줄(행)에서 계산한다.

export type TrayPhase = "sending" | "indexing" | "settled" | "cancelled";
export type TrayView = {
  phase: TrayPhase;
  /** 진행 중 "올리는 중", 끝나면 "올리기 결과"(세부 확정 12). */
  title: "올리는 중" | "올리기 결과";
  total: number;
  /** 서버가 파일을 받은 수(색인 중·완료·실패 포함). */
  sent: number;
  /** 아직 보내지 못한 수(전송 중일 때). */
  remaining: number;
  done: number;
  inProgress: number;
  failedJobs: UploadRow[];
  sendFailed: UploadRow[];
  /** 파일 대기: 서버에 대기 문서만 있고 이 화면이 보내는 중이 아니다. */
  waiting: UploadRow[];
  expired: UploadRow[];
  /** 진행 막대와 접힌 "7/12"가 쓰는 수: 전송 중은 보낸 수, 그 밖은 끝난 수. */
  count: number;
  percent: number;
  /** 다시 보낼 수 있는 실패 파일이 있다(File이 남아 있다). */
  canResend: boolean;
  allDone: boolean;
  notUploaded: number;
  cancelling: boolean;
};

const received = (row: UploadRow) => row.stage === "QUEUED" || row.stage === "RUNNING" || row.stage === "READY" || row.stage === "FAILED";

export function trayView(batch: UploadBatch): TrayView {
  const rows = batch.rows;
  const total = batch.total;
  const sent = rows.filter(received).length;
  const sending = batch.cancelling || rows.some((row) => row.send === "queued" || row.send === "sending");
  const done = rows.filter((row) => row.stage === "READY").length;
  const inProgress = rows.filter((row) => row.stage === "QUEUED" || row.stage === "RUNNING").length;
  const failedJobs = rows.filter((row) => row.stage === "FAILED");
  const sendFailed = rows.filter((row) => row.stage === "UPLOAD_PENDING" && row.send === "failed");
  const waiting = rows.filter((row) => row.stage === "UPLOAD_PENDING" && (row.send === "idle" || row.send === "failed"));
  const expired = rows.filter((row) => row.stage === "UPLOAD_EXPIRED");
  const phase: TrayPhase = batch.status === "CANCELLED" ? "cancelled" : sending ? "sending" : inProgress > 0 ? "indexing" : "settled";
  const count = phase === "sending" || phase === "cancelled" ? sent : done;
  return {
    phase,
    title: phase === "sending" || phase === "indexing" ? "올리는 중" : "올리기 결과",
    total,
    sent,
    remaining: Math.max(0, total - sent),
    done,
    inProgress,
    failedJobs,
    sendFailed,
    waiting: waiting.filter((row) => row.send !== "failed"),
    expired,
    count,
    percent: total === 0 ? 0 : Math.round((count / total) * 100),
    canResend: sendFailed.some((row) => row.hasFile),
    allDone: total > 0 && done === total,
    notUploaded: Math.max(0, total - sent),
    cancelling: batch.cancelling,
  };
}
