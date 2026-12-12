// 문서 상세(KH-S05)의 사용자 문구 한 곳(D3). 실패 원인과 할 일 문구는 upload/copy.ts의 failureText 표를 함께 쓴다(트레이와 같은 표).
// 확정(화면정의서 2026-12-12): 실패 알림 틀, 대기·처리 중 비활성 이유, 문서 삭제 대화상자, 동작 실패 여섯 줄, 공통 접근할 수 없는 문서.
// 가안은 "가안" 표시: 문서를 읽지 못함, 재조회 안내, 위험 영역 제목, 완료 알림.

export const detailCopy = {
  back: "문서 목록",
  scope: (value: string) => `열람 범위 ${value}`,
  scopeOrg: "조직 전체",
  scopeDepartments: "지정한 부서",
  status: { label: "작업 상태", active: "검색 중", job: "새 버전", recent: "최근 작업" },
  lifecycle: { draft: "저장 전", pending: "파일 대기" },
  failure: {
    title: (version: number) => `새 버전 v${version} 처리에 실패했습니다.`,
    cause: (cause: string) => `실패 원인: ${cause}`,
    stillSearching: (version: number) => `v${version} 버전은 계속 검색에 쓰입니다.`,
    nothingSearching: "아직 검색에 쓰이는 버전이 없습니다.",
  },
  actions: { label: "작업", replace: "원본 교체", retry: "다시 시도", reindex: "수동 재색인", send: "교체 요청", newFile: "새 원본 파일", noFile: "선택한 파일 없음", transfer: "파일 전송" },
  busyReason: (version: number) => `새 버전 v${version} 작업이 끝나면 누를 수 있습니다.`,
  danger: { title: "위험 영역", delete: "문서 삭제" },
  deleteDialog: {
    title: (name: string) => `"${name}" 문서를 삭제할까요?`,
    body: "삭제하면 이 문서는 바로 답변, 인용, 원문 보기에서 빠집니다. 지난 대화에서 이 문서를 인용한 답변은 다시 열 때 가려집니다. 화면에서 되돌릴 수 없습니다.",
    cancel: "취소",
    confirm: "문서 삭제",
  },
  unavailable: { title: "요청한 문서를 열 수 없습니다.", body: "문서 목록에서 다시 선택해 주세요." },
  loadFailed: "문서를 불러오지 못했습니다.", // 가안
  announce: { done: (version: number) => `새 버전 v${version} 처리가 끝나 검색에 쓰입니다.` }, // 가안
  loading: "문서를 불러오는 중",
} as const;
