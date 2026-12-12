import { ApiError } from "./client";

/** 쓰기 요청 하나의 Idempotency-Key(UUIDv4, API 명세서 1절·8절). */
export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}

/** 서버가 처리했을 수 있어 같은 키로 다시 보내야 하는 실패인가(연결 실패, 5xx, 429). 그 밖의 답은 서버가 끝낸 것이다. */
function mayHaveBeenProcessed(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true;
  return error.status >= 500 || error.status === 429;
}

/**
 * 사용자 의도 하나의 키 관리(API 명세서 8절). 같은 의도(같은 요청 내용)의 다시 보내기는 키를 그대로 쓰고,
 * 성공하거나 서버가 거절을 끝낸 뒤(업무 409는 거절 시점의 답을 키에 저장한다, 4a)와 내용이 바뀐 뒤의 새 시도는 새 키를 쓴다.
 */
export class WriteIntent {
  private pending: { signature: string; key: string } | null = null;

  /** signature는 요청을 정하는 값(대상, 이름 등)의 문자열이다. 작업은 받은 키로 요청을 보낸다. */
  async run<T>(signature: string, send: (idempotencyKey: string) => Promise<T>): Promise<T> {
    if (!this.pending || this.pending.signature !== signature) this.pending = { signature, key: newIdempotencyKey() };
    try {
      const result = await send(this.pending.key);
      this.pending = null;
      return result;
    } catch (error) {
      if (!mayHaveBeenProcessed(error)) this.pending = null;
      throw error;
    }
  }
}
