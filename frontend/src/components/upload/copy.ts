import { ApiError, NetworkError } from "@/lib/api/client";
import { retryHint } from "@/lib/api/failure";
import type { JobFailure, NextAction } from "@/lib/api/failure-types";
import type { SkipReason } from "@/lib/api/uploads";

// 올리기(트레이, 확인 대화상자, 파일 채우기)와 작업 실패 문구 한 곳(D3).
// 확정(화면정의서 2026-12-12): 트레이 제목·상태·취소됨 문구, 올리기 확인 대화상자(DR41), [남은 전송 취소], [실패한 파일 다시 보내기],
// "파일 대기"·"업로드 안 됨", 실패 원인 표(DR29와 새 코드 5개), 올리기 오류 문구 표와 묶음 상한 줄, 동작 실패 여섯 줄.
// 확정 목록에 없는 문구(접힌 한 줄, 알림 문장, 빈 계획 안내 등)는 이 파일 아래 "가안"으로 표시했다.

const ACTION_FAILED = {
  replace: "원본을 교체하지 못했습니다.",
  fill: "파일을 채우지 못했습니다.",
  retry: "다시 시도하지 못했습니다.",
  reindex: "재색인을 요청하지 못했습니다.",
  remove: "문서를 삭제하지 못했습니다.",
  cancel: "전송을 취소하지 못했습니다.",
} as const;

export const uploadCopy = {
  // [올리기] 메뉴(DR49)
  menu: { label: "올리기", file: "파일 올리기", folder: "폴더 올리기" },
  dropTarget: (folder: string) => `${folder}에 놓기`,
  // 확인 대화상자(DR41)
  confirm: {
    title: (folder: string) => `${folder}에 올리기`,
    counts: (folders: number, files: number) => (folders > 0 ? `폴더 ${folders}개와 파일 ${files}개를 올립니다.` : `파일 ${files}개를 올립니다.`),
    skipped: (count: number) => `건너뛸 파일 ${count}개`,
    scopeLegend: "열람 범위",
    scopeOrg: "조직 전체",
    scopeDepartments: "지정한 부서",
    defaultOption: (label: string) => `${label} (폴더 기본값)`,
    cancel: "취소",
    submit: "올리기",
    submitting: "올리는 중",
    limit: "한 번에 올릴 수 있는 파일 수나 전체 크기를 넘습니다. 나누어 올려 주세요.",
    forbidden: "이 계정에는 이 열람 범위로 올릴 권한이 없습니다.", // 가안
    nothing: "올릴 수 있는 파일이 없습니다.", // 가안
    failed: "올리기를 시작하지 못했습니다.", // 가안
  },
  // 건너뜀 이유(올리기 오류 문구 표)
  skipReason: {
    empty: "빈 파일은 올릴 수 없습니다.", // 가안(2026-12-12 리뷰): 서버는 0바이트 파일을 지원하지 않는 형식(FILE_UNSUPPORTED_TYPE)으로 건너뛰므로 화면이 이유를 나눈다
    unsupported: (extensions: readonly string[]) => `${extensions.join(", ")}만 올릴 수 있습니다.`,
    tooLarge: (limitMb: number | null) =>
      limitMb === null ? "파일이 크기 한도를 넘습니다. 문서를 나누거나 크기를 줄여 다시 선택해 주세요." : `파일이 ${limitMb} MB를 넘습니다. 문서를 나누거나 크기를 줄여 다시 선택해 주세요.`,
  },
  // 트레이(DR36, 세부 확정 12)
  tray: {
    label: "올리기 현황",
    running: "올리는 중",
    result: "올리기 결과",
    sending: (label: string, sent: number, total: number) => `${label} 전송 ${sent}/${total}`,
    indexing: (label: string, done: number, total: number) => `${label} 색인 ${done}/${total}`,
    finished: (label: string, done: number, total: number) => (done === total ? `${label} ${total}/${total}` : `${label} 완료 ${done}/${total}`),
    sendLine: (sent: number, remaining: number) => `전송 ${sent}개 완료 · 남은 ${remaining}개`,
    indexLine: (sent: number, done: number, inProgress: number) => `전송 ${sent}개 완료 · 색인 ${done}개 완료 · 처리 중 ${inProgress}개`,
    allDone: (count: number) => `완료 ${count}개`,
    failedLine: (count: number) => `실패 ${count}개`,
    cancelledTitle: "취소됨",
    cancelledLine: (sent: number, rest: number) => `전송 ${sent}개는 올라갔고 남은 ${rest}개는 올리지 않았습니다.`,
    cancelRemaining: "남은 전송 취소",
    resendFailed: "실패한 파일 다시 보내기",
    skipped: (count: number) => `건너뜀 ${count}개`,
    waiting: "파일 대기",
    expired: "업로드 안 됨",
    fill: "파일 채우기",
    detail: "상세",
    close: "닫기",
    fileSending: (name: string) => `${name} 전송 중`,
    sendingNow: "전송 중",
    // 가안
    collapsedLine: (done: number, total: number) => `올리는 중 ${done}/${total}`,
    expand: "올리기 현황 펼치기",
    collapse: "올리기 현황 접기",
    loadFailed: "올리기 현황을 불러오지 못했습니다.",
    folderButtonProgress: (count: number, total: number) => `${count}/${total}`,
  },
  // 스크린리더 알림(묶음 단위, polite, DR43)
  announce: {
    started: (count: number) => `올리기를 시작했습니다. 파일 ${count}개`,
    indexed: (count: number) => `색인 ${count}개 완료`,
    finished: (done: number, failed: number) => (failed > 0 ? `올리기가 끝났습니다. 완료 ${done}개, 실패 ${failed}개` : `올리기가 끝났습니다. 완료 ${done}개`),
    cancelled: (sent: number, rest: number) => `올리기를 취소했습니다. 전송 ${sent}개는 올라갔고 남은 ${rest}개는 올리지 않았습니다.`,
    listIndexed: (count: number) => `색인 ${count}개 완료`,
  },
  // 파일 채우기(세부 확정 17)
  fillFile: { label: "파일 채우기", pickerLabel: "채울 파일 고르기" },
  // 파일 입력 아래와 트레이의 파일별 전송 거절(올리기 오류 문구 표)
  sendError: {
    encrypted: "암호가 걸린 PDF는 올릴 수 없습니다. 암호를 푼 파일을 선택해 주세요.",
    notArrived: "올리기 결과를 확인하지 못했습니다. 트레이나 문서 목록에서 올라갔는지 확인한 뒤 다시 시도해 주세요.",
    formatMismatch: "문서와 같은 형식의 파일이 아닙니다. 같은 형식의 파일을 선택하거나 새 문서로 올려 주세요.",
    failed: "파일을 보내지 못했습니다.", // 가안
  },
  failed: ACTION_FAILED,
} as const;

/** 작업 실패 원인과 할 일(화면정의서 KH-S05 실패 원인 표). 화면은 failure.code만 믿는다. 모르는 코드는 INTERNAL_ERROR 문구다. */
export type FailureAction = "replace" | "retry" | "contact";
export type FailureText = { cause: string; todo: string; action: FailureAction };

const CONTACT = "운영자에게 문의해 주세요.";

const FAILURE_TEXT: Record<string, FailureText> = {
  PDF_ENCRYPTED: { cause: "암호가 걸린 PDF입니다.", todo: "암호를 푼 파일을 선택해 주세요.", action: "replace" },
  PDF_CORRUPTED: { cause: "파일을 읽을 수 없습니다.", todo: "원본 PDF를 다시 저장한 뒤 선택해 주세요.", action: "replace" },
  PDF_NO_TEXT: { cause: "글자를 읽을 수 없는 PDF입니다.", todo: "글자를 선택할 수 있는 PDF로 바꿔 주세요.", action: "replace" },
  PDF_PAGE_LIMIT: { cause: "쪽 수가 설정된 한도를 넘습니다.", todo: "문서를 나누거나 쪽 수를 줄여 다시 선택해 주세요.", action: "replace" },
  PARSE_TIMEOUT: { cause: "처리 시간이 너무 오래 걸려 중단했습니다.", todo: "또 실패하면 문서를 나누거나 쪽 수를 줄여 원본 교체해 주세요.", action: "retry" },
  EMBEDDING_FAILED: { cause: "검색에 쓸 정보를 만들지 못했습니다.", todo: "잠시 뒤에 시도해 주세요.", action: "retry" },
  LIMIT_EXCEEDED: { cause: "쪽·장·행 수가 처리할 수 있는 한도를 넘습니다.", todo: "문서를 나누거나 크기를 줄여 다시 선택해 주세요.", action: "replace" },
  ARCHIVE_TOO_LARGE: { cause: "파일 안의 내용이 처리할 수 있는 크기를 넘습니다.", todo: "내용을 줄이거나 문서를 나누어 다시 선택해 주세요.", action: "replace" },
  LOCATOR_MISMATCH: { cause: "근거 위치를 확인하지 못해 처리를 끝내지 못했습니다.", todo: CONTACT, action: "contact" },
  FORMAT_MISMATCH: { cause: "문서와 같은 형식의 파일이 아닙니다.", todo: "같은 형식의 파일을 선택하거나 새 문서로 올려 주세요.", action: "replace" },
  PARSE_RESOURCE_LIMIT: { cause: "파일이 너무 복잡해 처리를 중단했습니다.", todo: "문서를 나누거나 크기를 줄여 다시 선택해 주세요.", action: "replace" },
  WORKER_LOST: { cause: "처리가 여러 번 중단되어 끝내지 못했습니다.", todo: CONTACT, action: "contact" },
  STALE_TARGET: { cause: "더 새로운 요청이 있어 이 처리는 사용되지 않았습니다.", todo: "", action: "retry" },
  INTERNAL_ERROR: { cause: "처리 중 문제가 생겼습니다.", todo: "반복되면 운영자에게 문의해 주세요.", action: "retry" },
};

const ACTION_OF: Record<NextAction, FailureAction> = { REPLACE_FILE: "replace", RETRY: "retry", CONTACT_OPERATOR: "contact" };

/** 실패 사유의 원인·할 일 문구. 표에 없는 코드는 INTERNAL_ERROR 문구를 쓰되, 버튼은 서버가 준 next_action을 따른다. */
export function failureText(failure: Pick<JobFailure, "code" | "next_action">): FailureText {
  const known = FAILURE_TEXT[failure.code];
  if (known) return known;
  return { ...FAILURE_TEXT.INTERNAL_ERROR, action: ACTION_OF[failure.next_action] ?? "retry" };
}

export type SendErrorContext = { supportedExtensions: readonly string[]; limitMb: (file: string) => number | null; fileName: string };

/** 파일 하나 보내기가 실패한 이유 한 줄(올리기 오류 문구 표). 둘째 줄이 필요한 일반 실패는 retryHint다. */
export function sendErrorLines(error: unknown, context: SendErrorContext): string[] {
  if (error instanceof NetworkError) return [uploadCopy.sendError.notArrived];
  if (error instanceof ApiError) {
    if (error.code === "FILE_UNSUPPORTED_TYPE" || error.code === "PDF_UNSUPPORTED_TYPE") return [uploadCopy.skipReason.unsupported(context.supportedExtensions)];
    if (error.code === "FILE_TOO_LARGE" || error.code === "PDF_TOO_LARGE") {
      return [uploadCopy.skipReason.tooLarge(context.limitMb(context.fileName))];
    }
    if (error.code === "PDF_ENCRYPTED") return [uploadCopy.sendError.encrypted];
    if (error.code === "FORMAT_MISMATCH") return [uploadCopy.sendError.formatMismatch];
    // 파일 하나의 LIMIT_EXCEEDED는 쪽·장·행 수 초과(작업 실패 문구와 같다). 묶음 상한 문구는 확인 대화상자(reviewError)가 맡는다.
    if (error.code === "LIMIT_EXCEEDED") return [`${FAILURE_TEXT.LIMIT_EXCEEDED.cause} ${FAILURE_TEXT.LIMIT_EXCEEDED.todo}`];
  }
  return [uploadCopy.sendError.failed, retryHint(error)];
}

export const skipReasonLine = (reason: SkipReason | "FILE_EMPTY", extensions: readonly string[], limitMb?: number) =>
  reason === "FILE_EMPTY" ? uploadCopy.skipReason.empty : reason === "FILE_UNSUPPORTED_TYPE" ? uploadCopy.skipReason.unsupported(extensions) : uploadCopy.skipReason.tooLarge(limitMb ?? null);
