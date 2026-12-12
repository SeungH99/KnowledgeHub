/** 색인 작업 실패 사유(API 명세서 3절 failure). 화면은 code만 믿고 문구를 고정해 쓴다(화면정의서 DR29). */
export type NextAction = "REPLACE_FILE" | "RETRY" | "CONTACT_OPERATOR";
export type JobFailure = { code: string; message: string; next_action: NextAction };
