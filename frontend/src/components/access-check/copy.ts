// 접근 판정 확인(KH-S07) 사용자 문구 한 곳(D3).
// 확정(화면정의서 2026-12-12): 빈 상태, 범위 밖 중립 오류, 조회 실패, 허용·거절 값, 공통 역할 제한과 시연 차단(admin/restricted-screen.tsx).
// 가안: 사유 표의 설명 문장, 목록 안내(불러오는 중, 일치 없음, 개수), 판정 결과 알림 문장. 사유 표는 API가 코드와 통과 여부만 주므로 부서 이름 같은 세부는 쓰지 않는다.

export const accessCopy = {
  title: "접근 판정 확인",
  user: "사용자",
  document: "문서",
  judge: "판정",
  judging: "판정 중",
  empty: "사용자와 문서를 하나씩 선택하면 판정 결과가 여기에 나옵니다.",
  outOfScope: { title: "판정할 수 없는 요청입니다.", body: "목록에서 사용자와 문서를 다시 선택해 주세요." },
  failed: { title: "판정 결과를 불러오지 못했습니다.", body: "선택한 사용자와 문서는 그대로 있습니다. 다시 시도해 주세요.", retry: "다시 시도" },
  result: {
    title: "판정 결과",
    allowed: "허용",
    denied: "거절",
    decidedAt: (when: string) => `판정 시각 ${when}`,
    announce: (allowed: boolean) => `판정 결과는 ${allowed ? "허용" : "거절"}입니다.`, // 가안
    columns: { reason: "사유", verdict: "판정", detail: "설명" },
  },
  reasons: {
    MEMBERSHIP: { label: "멤버십", passed: "조직의 유효 멤버입니다.", failed: "조직의 유효 멤버가 아닙니다." },
    DEPARTMENT: { label: "부서", passed: "문서의 열람 범위 안에 있습니다.", failed: "문서의 열람 범위 밖에 있습니다." },
    DELETED: { label: "삭제", passed: "삭제되지 않은 문서입니다.", failed: "삭제된 문서입니다." },
    ACTIVE_VERSION: { label: "활성 버전", passed: "검색에 쓰이는 버전이 있습니다.", failed: "검색에 쓰이는 버전이 없습니다." },
  },
  /** API가 나중에 사유 코드를 더해도 화면이 깨지지 않게 하는 일반 행(가안, 2026-12-12 리뷰). */
  otherReason: { label: "그 밖의 사유", passed: "이 사유는 통과했습니다.", failed: "이 사유에서 거절되었습니다." },
  combo: {
    loading: "불러오는 중",
    noUser: "일치하는 사용자가 없습니다.",
    noDocument: "일치하는 문서가 없습니다.",
    userCount: (count: number) => `사용자 ${count}명`,
    documentCount: (count: number) => `문서 ${count}개`,
    failed: "목록을 불러오지 못했습니다.",
  },
} as const;
