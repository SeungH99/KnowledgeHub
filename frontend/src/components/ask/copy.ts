import type { BandGroup, QueryFailure } from "./ask-model";

// 질의 화면(KH-S03)의 사용자 문구 한 곳. 확정 문구는 화면정의서(KH-S03 오류 표, 답변 구성 DR5, 확인 대화상자 DR26, 추가 문구 DR28·DR29)와 같다.
// 표에 없는 문구는 "가안"이라고 적었고 ux-copy로 확정되면 여기 한 줄씩 고친다. 숨은 문서·폴더의 이름이나 존재를 드러내는 문구는 쓰지 않는다.

export const askCopy = {
  // 화면
  heading: "문서 질의",
  intro: "내가 볼 수 있는 사내 규정에 근거해 답합니다",
  seedLabel: "예시 질문",
  folderChipsLabel: "볼 수 있는 폴더",
  noDocuments: "아직 볼 수 있는 문서가 없습니다.",
  manageDocuments: "문서 관리",
  loadingConversation: "대화를 불러오는 중",
  // 공개 시연 안내(DR14). 남은 횟수는 보이지 않는다(DR15).
  demoNotice: "같은 질문을 영업팀으로 해 보세요",
  turnLabel: (index: number) => `답변 ${index}`,
  // 첫 화면을 불러오지 못했을 때(가안): 예시 질문과 폴더 칩 자리만 비고 입력창은 쓸 수 있다.
  firstScreenFailed: "예시 질문을 불러오지 못했습니다.",
  openFailed: { title: "대화를 불러오지 못했습니다.", retry: "다시 불러오기" },

  // 입력창(DR29)
  composerLabel: "질문",
  placeholder: "질문을 입력하세요",
  lockedPlaceholder: "답변이 끝나면 질문할 수 있습니다.",
  hint: "Enter 보내기 · Shift+Enter 줄바꿈",
  submit: "질문",
  empty: "질문을 입력해 주세요.",
  tooLong: (max: number, length: number) => `질문은 ${max}자까지 쓸 수 있습니다. 지금 ${length}자입니다.`,

  // 범위 칩(DR42)
  scopeAll: "범위: 볼 수 있는 모든 문서",
  scopeOf: (name: string) => `범위: ${name}`,
  scopeClear: "범위 지우기",
  scopeFoundIn: (name: string) => `${name}에서 찾음`,
  scopeUnknown: "범위를 지정한 질문",
  // 폴더 고르기 창. 제목과 버튼은 가안이다(DR42는 "옮기기 대화상자 모양을 재사용"이라고만 정했다).
  scopePicker: { title: "질문 범위 고르기", treeLabel: "질문 범위", cancel: "취소", confirm: "범위로 정하기" },

  // 단계(DR6). 단계 이름은 서버가 알려 주는 말과 같다.
  stagesLabel: "진행 단계",
  stage: { searching: "근거 검색", generating: "답변 작성", verifying: "인용 확인" },
  stageState: { done: "완료", current: "진행 중", waiting: "대기" },
  // 단계 알림(polite). 문구는 SB 예시("답변 작성 중")를 따른 가안이다.
  stageAnnounce: { searching: "근거 검색 중", generating: "답변 작성 중", verifying: "인용 확인 중" },
  working: "작성 중",
  failedTurn: "답변을 만들지 못했습니다",
  hiddenAnswer: "이 답변은 지금 확인할 수 없습니다",

  // 답(DR2, DR16)
  verified: "모든 문장을 원문 인용으로 확인했습니다",
  aboutAnswer: "이 답변에 대해",
  // 접힘 영역(가안): 검색 경로와 판정 시각(DR16). 평가 리포트 링크는 리포트 공개 이슈에서 더한다.
  retrievalPath: (path: string) => `검색 경로 ${path === "hybrid" ? "하이브리드" : path === "vector_baseline" ? "기준선" : path}`,
  decidedAt: (when: string) => `판정 시각 ${when}`,
  sourcesLabel: (count: number) => `출처 ${count}개`,
  sourceName: (number: number, title: string, label: string) => `출처 ${number}, ${title}, ${label}`,
  markerName: (number: number, title: string, label: string) => `출처 ${number}, ${title} ${label}`,
  // 권한·버전이 바뀌어 근거를 확인할 수 없게 된 출처(DR9): 문서명을 지우고 이 표기만 남긴다.
  sourceUnavailable: (number: number) => `출처 ${number}, 확인 불가`,
  unavailableShort: "확인 불가",
  sourceMeta: (versionNo: number, label: string) => `v${versionNo} · ${label}`,

  // 결과 띠(DR5, DR26)
  evidenceTitle: "답변을 만들지 못해 관련 원문만 보여드립니다",
  evidenceLine: {
    transient: "답변 생성이 잠시 원활하지 않습니다. 잠시 뒤 다시 시도해 주세요.",
    limit: "지금은 답변을 새로 만들 수 없습니다. 아래 원문으로 확인해 주세요.",
    verification: "모든 문장을 원문으로 확인하지 못해 답변을 보여드리지 않습니다. 아래 원문으로 확인해 주세요.",
  } satisfies Record<BandGroup, string>,
  excerptLabel: "관련 원문",
  withheldTitle: "현재 접근 가능한 자료에서 답변의 근거를 확인하지 못했습니다",
  withheldLine: "질문 바꾸기 · 예시 질문",
  widenScope: "범위 넓혀 다시 묻기",
  retry: "다시 시도",
  reload: "대화 다시 불러오기",

  // 요청 실패(DR10 오류 표). 첫 줄이 제목이다.
  failure: {
    search: { title: "근거를 찾다가 문제가 생겼습니다.", body: "질문은 그대로 있습니다. 다시 시도해 주세요." },
    network: { title: "서버와 연결이 끊겼습니다.", body: "답변이 이미 만들어지고 있을 수 있습니다. 대화를 다시 불러와 확인해 주세요." },
    in_progress: { title: "이전 질문의 답변을 만드는 중입니다.", body: "그 답변이 끝난 뒤 다시 질문해 주세요." },
    app_limit: { title: "지금은 질문을 받을 수 없습니다.", body: "잠시 뒤 다시 질문해 주세요." },
    rejected: { title: "요청을 처리하지 못했습니다.", body: "화면을 새로고침한 뒤 다시 시도해 주세요." },
    conversation_missing: { title: "대화를 찾을 수 없습니다.", body: "삭제되었거나 주소가 잘못되었을 수 있습니다. 새 대화를 시작하거나 지난 대화에서 골라 주세요." },
    session: { title: "로그인이 만료되었습니다.", body: "다시 로그인하면 쓰던 질문이 입력창에 남아 있습니다. 자동으로 보내지는 않습니다." },
  } satisfies Record<QueryFailure, { title: string; body: string }>,
  // 네트워크 오류에 [대화 다시 불러오기]를 줄 수 없을 때(대화가 아직 만들어지지 않았다)만 쓰는 둘째 줄(가안). 첫 줄은 오류 표의 "서버와 연결이 끊겼습니다."다.
  networkNoConversation: "다시 시도해 주세요.",

  // 알림(polite, alert)
  arrived: (count: number) => `답변이 도착했습니다. 출처 ${count}개.`,
  sending: "질문을 보냈습니다.",

  // 세션 만료 제자리 로그인(DR11, DR28, DR29)
  session: {
    title: "로그인이 만료되었습니다.",
    body: "다시 로그인하면 쓰던 질문이 입력창에 남아 있습니다. 자동으로 보내지는 않습니다.",
    username: "로그인 ID",
    password: "비밀번호",
    submit: "로그인",
    toLogin: "로그인 화면으로",
    // 로그인 실패 문구는 KH-S01과 같은 말이다(가안: 이 대화상자 안 알림 제목과 둘째 줄).
    failedTitle: "로그인하지 못했습니다.",
    failedBody: "로그인 ID와 비밀번호를 확인한 뒤 다시 입력해 주세요.",
    networkTitle: "서버에 연결하지 못했습니다.",
    networkBody: "인터넷 연결을 확인한 뒤 다시 로그인해 주세요.",
  },

  // 대화 삭제(DR26, DR28)
  deleteDialog: {
    title: "이 대화를 삭제할까요?",
    body: (title: string) => `"${title}"의 질문과 답변이 바로 지워집니다. 되돌릴 수 없습니다.`,
    cancel: "취소",
    confirm: "대화 삭제",
    // 삭제 실패 줄은 가안이다. 둘째 줄은 이슈 12 로그아웃 실패와 같은 규칙(lib/api/failure.ts).
    failed: "대화를 삭제하지 못했습니다.",
  },
  deleteLabel: (title: string) => `대화 삭제: ${title}`,
} as const;
