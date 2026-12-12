import { ApiError, NetworkError } from "./client";

/** 동작이 실패했을 때 알림 둘째 줄(복구 안내). 연결 문제, 요청 제한, 그 밖을 나눈다. */
export function retryHint(error: unknown): string {
  if (error instanceof NetworkError) return "인터넷 연결을 확인한 뒤 다시 시도해 주세요.";
  if (error instanceof ApiError && error.status === 429) return "요청이 너무 많습니다. 잠시 뒤 다시 시도해 주세요.";
  return "잠시 뒤 다시 시도해 주세요.";
}
