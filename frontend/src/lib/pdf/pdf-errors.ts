// pdf.js가 원문(`file/`, Range)을 읽다 받은 오류가 접근 거절인가. 권한 철회·삭제·버전 교체는 서버가 모두 같은 404로 답한다(API 명세서 5절).
// pdf.js의 응답 오류(`ResponseException`)는 `status`를 싣는다. 그 밖(손상된 파일, 네트워크, 렌더 취소, 5xx)은 거절이 아니라 "원문을 불러오지 못했습니다"다.
// 거절은 404 하나다. 읽기 API는 403을 보내지 않고(ADMIN 전용이 아니라 ANY_ROLE), 401은 세션 만료라 로그인 뒤 다시 시도하면 된다.
const REFUSALS = new Set([404]);

export function isPdfRefusal(error: unknown, depth = 0): boolean {
  if (!error || typeof error !== "object" || depth > 2) return false;
  const { status, cause } = error as { status?: unknown; cause?: unknown };
  if (typeof status === "number" && REFUSALS.has(status)) return true;
  return isPdfRefusal(cause, depth + 1);
}
