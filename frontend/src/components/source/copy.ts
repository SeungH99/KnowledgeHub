// 출처 패널(KH-S06)과 열람 전용 문서 화면(KH-S10)의 사용자 문구 한 곳. 확정 문구는 화면정의서(공통 상태와 접근 규칙, KH-S06, KH-S10, 세부 확정 5~7·24)와 같다.
// 표에 없는 문구는 "가안"이라고 적었고 ux-copy로 확정되면 여기 한 줄씩 고친다. 접근 밖 자료의 이름·위치·건수를 드러내는 문구는 쓰지 않는다.

export const sourceCopy = {
  // 패널 머리(SB-KH-S06 ①: "출처 1/2" + [이전] [다음] [닫기])
  panelLabel: "출처 패널",
  title: "출처",
  position: (index: number, total: number) => `${index}/${total}`,
  previous: "이전 출처",
  next: "다음 출처",
  close: "출처 패널 닫기",

  // 본문
  sentence: (text: string) => `"${text}"`,
  meta: (versionNo: number, location: string) => `v${versionNo} · ${location}`,
  openDocument: "문서 화면에서 열기",
  openOriginal: "원문 열기",
  // 로딩(DR8): 문서명·위치는 흐리게 두지 않고(a11y 검토 1.4.3) text-muted 색으로 두고 옆에 확인 중 글자를 붙인다.
  loadingNote: "확인 중",
  // 화면정의서 공통 상태 표 "원문 조회 실패" 행
  originalFailed: { title: "원문을 불러오지 못했습니다.", body: "근거 문단은 위에 그대로 있습니다. 다시 시도해 주세요.", retry: "원문 다시 시도" },
  // 권한 또는 버전 변경(DR9). 이 한 줄만 보인다.
  unavailable: "이 근거는 지금 확인할 수 없습니다",
  // 근거 조회 자체가 실패했을 때(가안): 권한 거절(404)이 아닌 연결·서버 문제다. 권한을 짐작하게 하는 말은 쓰지 않는다.
  chunkFailed: { title: "근거를 불러오지 못했습니다.", body: "다시 시도해 주세요.", retry: "다시 시도" },

  // 원문 뷰어(DR22, DR28): 패널 본문을 대신하고 [근거로 돌아가기]와 위치(쪽) 표시를 둔다.
  backToEvidence: "근거로 돌아가기",
  originalHeading: (page: number) => `원문 ${page}쪽`,
  originalPageLabel: (title: string, page: number) => `${title} 원문 ${page}쪽`,
  loadingOriginal: "원문을 불러오는 중",
  // 강조 영역의 읽히는 이름(a11y 검토: 면만으로는 색 단서라 글자 이름을 붙인다). 가안.
  highlightLabel: "근거 문단",

  // 근거 부분(DR33): 줄 범위는 줄 번호를 같이 보인다. 위치 이름은 서버의 location_label을 그대로 쓴다.
  lineRangeLabel: (label: string) => `${label}, 줄 번호 포함`,
  // 지원하지 않는 위치 종류(2단계 형식)는 문단만 보인다.
  evidenceLabel: "근거 부분",
  // 상주 알림(polite). 가안.
  announceLoading: "근거를 불러오는 중",
  announceUnavailable: "이 근거는 지금 확인할 수 없습니다",
} as const;

export const viewerCopy = {
  // 공통 "접근할 수 없는 문서"(화면정의서 공통 상태 표). 없는·권한 없는·지운·저장 전 문서가 같은 문구다.
  inaccessible: { title: "요청한 문서를 열 수 없습니다.", body: "문서 목록에서 다시 선택해 주세요." },
  backToDocuments: "문서 목록으로",
  // 로딩·조회 실패(KH-S10: 제자리 InlineAlert + [다시 시도]). 문구는 가안.
  loading: "문서를 불러오는 중",
  failed: { title: "문서를 불러오지 못했습니다.", body: "잠시 뒤 다시 시도해 주세요.", retry: "다시 시도" },
  // 옛 버전 띠(확장 D67): 서버가 notice.message로 고정해 준다. 이 문구는 서버 문구가 없을 때의 대비다.
  changed: (cited: number, current: number) => `문서가 바뀌었습니다. 인용한 v${cited} 대신 현재 v${current}을 보여 줍니다`,
  version: (versionNo: number) => `v${versionNo}`,
  meta: (versionNo: number, location: string | null) => (location ? `v${versionNo} · ${location}` : `v${versionNo}`),
  // 쪽 이동(세부 확정 24): [이전 쪽]/[다음 쪽] + "2 / 6쪽"
  previousPage: "이전 쪽",
  nextPage: "다음 쪽",
  pageOf: (page: number, total: number) => `${page} / ${total}쪽`,
  pdfPageLabel: (title: string, page: number) => `${title} ${page}쪽`,
  loadingPdf: "원문을 불러오는 중",
  pdfFailed: { title: "원문을 불러오지 못했습니다.", body: "잠시 뒤 다시 시도해 주세요.", retry: "다시 시도" },
  highlightLabel: sourceCopy.highlightLabel,
  iframeTitle: (title: string) => title,
  // 이 배포에서 아직 열 수 없는 뷰어 종류(2단계 형식). 가안.
  unsupported: { title: "이 형식은 아직 문서 화면에서 볼 수 없습니다.", body: "원본은 문서 목록에서 확인해 주세요." },
} as const;
