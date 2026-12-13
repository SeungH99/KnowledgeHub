// 원문 편집기(KH-S09)의 사용자 문구 한 곳(D3). 확정: 화면정의서 KH-S09·대화상자 표·오류 표·상태 표와 사용자 확정(2026-12-13) 문구.
// "(2026-12-13 확정)"은 사용자가 2026-12-13에 확정한 문구라는 표시다(추천안으로 올린 문구와 이슈 17이 새로 쓴 문구를 모두 그대로 확정했다). 문구 문자열은 확정 전후로 바뀌지 않았다.
// 실패 둘째 줄의 공통 규칙(연결 실패, 429, 그 밖)은 lib/api/failure.ts의 retryHint가 만든다.

export const editorCopy = {
  loading: "편집기를 여는 중",
  back: "문서 목록",
  crumbLabel: "현재 위치",
  close: "닫기",
  save: "저장해 새 버전 만들기",
  saving: "저장 중", // (2026-12-13 확정)
  editorLabel: (name: string) => `${name} 원문`,
  sourceHeading: "원문",
  previewHeading: "미리보기",
  previewNote: "보여 줄 때 안전하지 않은 요소는 빠집니다", // 화면정의서 DR39
  previewLabel: "미리보기",
  tabsLabel: "원문 또는 미리보기",
  scope: (name: string) => `열람 범위: ${name}`,
  scopeOrg: "조직 전체",
  scopeDepartments: "지정한 부서",
  scopeChange: "바꾸기",
  unsavedDocument: "저장 전",
  searchNone: "검색 버전 없음",

  // 상태 줄 4상태(DR39, DR37)
  status: {
    label: "임시 저장 상태",
    saved: (time: string) => `임시 저장됨 · ${time}`,
    saving: "임시 저장 중",
    failed: "임시 저장 실패",
    failedNote: "입력한 내용은 이 화면에 남아 있습니다.", // 화면 읽기 프로그램용 보충 (2026-12-13 확정)
    retry: "다시 시도",
    lost: "편집 잠금이 풀렸습니다",
  },

  // 읽기 전용 띠와 [편집 시작](DR37)
  lock: {
    heldBy: (name: string) => `${name} 님이 편집 중입니다. 끝나면 편집할 수 있습니다.`,
    start: "편집 시작",
    starting: "여는 중", // (2026-12-13 확정)
    openedLatest: "최신 버전을 읽기 전용으로 열었습니다. 내 내용은 '내 이전 내용'에 남아 있습니다.", // (2026-12-13 확정)
    openedLatestEditable: "내 내용을 '내 이전 내용'에 남기고 최신 버전을 열었습니다.", // (2026-12-13 확정)
  },
  narrow: "큰 화면에서 편집할 수 있습니다.", // 화면정의서 768 미만
  narrowView: "열람 화면에서 보기", // (2026-12-13 확정)

  // 저장 완료(DR39)와 저장·임시 저장 거절
  saved: (version: number) => [`새 버전 v${version}를 저장했습니다.`, "색인이 끝나면 검색에 쓰입니다."] as const, // 두 줄로 나눠 그린다(SB). 읽을 때는 한 문장이다
  tooLarge: "문서가 너무 커서 저장하지 못했습니다. 내용을 나누어 저장해 주세요.", // 세부 확정 25
  schemaViolation: ["저장할 수 없는 내용이 들어 있어 저장하지 못했습니다.", "운영자에게 문의해 주세요."], // (2026-12-13 확정)
  saveFailed: "새 버전을 저장하지 못했습니다.", // 둘째 줄은 retryHint (2026-12-13 확정)
  empty: ["내용이 비어 있어 저장할 수 없습니다.", "내용을 입력한 뒤 저장해 주세요."], // (2026-12-13 확정)
  forbiddenScope: ["이 계정에는 이 열람 범위로 저장할 권한이 없습니다.", "열람 범위를 바꾼 뒤 다시 저장해 주세요."], // (2026-12-13 확정)

  // 편집 시작 실패
  openFailed: {
    title: "편집기를 열지 못했습니다.", // 둘째 줄은 retryHint (2026-12-13 확정)
    retry: "다시 시도",
    unreadable: ["편집기에서 열 수 없는 글자가 들어 있습니다.", "원본 파일을 고쳐 새 버전으로 올려 주세요."], // 422 (2026-12-13 확정)
    tooLarge: ["문서가 너무 커서 편집기로 열 수 없습니다.", "파일을 줄여 새 버전으로 올려 주세요."], // 413 (2026-12-13 확정)
    unsupported: ["이 문서는 편집기로 열 수 없습니다.", "문서 화면에서 새 버전을 올려 바꿔 주세요."], // (2026-12-13 확정)
    unavailable: { title: "요청한 문서를 열 수 없습니다.", body: "문서 목록에서 다시 선택해 주세요." }, // 화면정의서 공통 접근할 수 없는 문서(문서 상세와 같다)
  },

  // 첫 저장 범위 확인(DR53)과 [바꾸기]
  scopeDialog: {
    legend: "열람 범위",
    firstTitle: "열람 범위를 확인해 주세요", // (2026-12-13 확정)
    firstBody: "저장하면 이 문서가 고른 범위에서 검색됩니다.", // (2026-12-13 확정)
    firstConfirm: "이 범위로 저장", // (2026-12-13 확정)
    changeTitle: "열람 범위 바꾸기", // (2026-12-13 확정)
    changeBody: "처음 저장할 때 이 범위로 검색에 들어갑니다.", // (2026-12-13 확정)
    changeConfirm: "바꾸기", // (2026-12-13 확정)
    cancel: "취소",
    defaultOption: (label: string) => `${label} (폴더 기본값)`, // 올리기 확인과 같은 틀
  },

  // 저장 충돌(DR37, 세부 확정 21·22)
  conflict: {
    title: "다른 버전이 먼저 저장되었습니다",
    body: "내 내용은 임시 저장으로 남아 있습니다.",
    previous: "이전 충돌 사본을 이번 내용으로 바꿉니다.",
    viewPrevious: "이전 사본 보기",
    copyAndOpen: "내 내용 복사하고 최신 버전 열기",
    keepViewing: "내 내용 계속 보기",
    failed: "내 내용을 복사하지 못했습니다.", // 둘째 줄은 retryHint (2026-12-13 확정)
    notSaved: "내용을 임시 저장하지 못했습니다.", // (2026-12-13 확정)
  },
  previousPanel: {
    title: "내 이전 내용", // (2026-12-13 확정)
    description: (when: string) => `${when}에 남겨 둔 내용입니다. 30일 동안 보관합니다.`, // (2026-12-13 확정)
    close: "닫기",
    open: "내 이전 내용 보기", // (2026-12-13 확정) 충돌 뒤 사본을 다시 여는 단추
    loadFailed: "내 이전 내용을 불러오지 못했습니다.", // (2026-12-13 확정)
    loading: "내 이전 내용을 불러오는 중",
  },

  // 편집 중 이동(대화상자 표)
  leave: {
    title: "편집을 멈추고 나갈까요?",
    body: "임시 저장되지 않은 변경이 사라집니다.",
    stay: "계속 편집",
    leave: "나가기",
  },
} as const;

/** 시각 표시 "12:04"(24시간, 시스템 시간대). */
export function clock(date: Date): string {
  return new Intl.DateTimeFormat("sv-SE", { hour: "2-digit", minute: "2-digit", hour12: false }).format(date);
}

/** "12월 13일 12:04". 내 이전 내용 설명에 쓴다. */
export function monthDayClock(date: Date): string {
  return `${date.getMonth() + 1}월 ${date.getDate()}일 ${clock(date)}`;
}
