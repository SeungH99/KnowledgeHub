import type { FormatItem } from "@/lib/api/library";

// 탐색기(KH-S04) 화면의 사용자 문구 한 곳. 가안 문구는 D3(ux-copy)에서 확정되면 여기 한 줄씩 고친다.
// 확정 문구: 빈 상태 DR35, 불러오기 실패 DR40, 형식 변경 거절 DR38, 이름 칸 aria-label, 행 메뉴 이름, 옮기기 제목(세부 확정 26).
// 나머지(폴더 지우기·거절, 이름 충돌, 옮기기 비활성 이유, 작업 실패 줄)는 가안이다.

export const copy = {
  // 화면
  title: { admin: "문서 관리", reader: "문서" },
  treeLabel: "폴더",
  breadcrumbLabel: "현재 위치",
  askInFolder: "이 폴더에 질문",
  newMenu: "새로 만들기",
  upload: "올리기",
  collapseTree: "폴더 트리 접기",
  expandTree: "폴더 트리 펼치기",
  openTree: "폴더 트리 열기",
  closeTree: "폴더 트리 닫기",
  backToParent: "상위 폴더로",
  noParentLabel: "상위 폴더 없음",
  // 목록
  columns: { name: "이름", active: "검색 중", job: "새 버전", scope: "열람 범위", updated: "수정", actions: "작업" },
  scopeOrg: "조직 전체",
  scopeDepartments: "지정한 부서",
  draftState: "저장 전",
  pendingState: "파일 대기",
  expiredState: "업로드 안 됨",
  statusFailed: "상태를 불러오지 못했습니다.",
  recheck: "다시 조회",
  recheckLabel: (name: string) => `${name} 다시 조회`,
  noValue: "-",
  listCaption: (folder: string) => `${folder} 안의 폴더와 문서`,
  // 상태
  loadingTree: "폴더를 불러오는 중",
  loadingList: "목록을 불러오는 중",
  treeFailed: "폴더를 불러오지 못했습니다.",
  listFailed: { title: "목록을 불러오지 못했습니다.", body: "다시 시도해 주세요." },
  retry: "다시 시도",
  emptyAdmin: { title: "이 폴더가 비어 있습니다.", body: "파일이나 폴더를 끌어다 놓거나 새로 만들어 보세요." },
  emptyReader: "아직 볼 수 있는 문서가 없습니다.",
  // 행 메뉴
  rowActions: (name: string) => `${name} 작업`,
  menu: { open: "열기", rename: "이름 바꾸기", move: "옮기기...", remove: "지우기", ask: "이 폴더에 질문", detail: "상세", edit: "편집" },
  // 인라인 이름(DR38)
  newDocumentName: "새 문서 이름",
  newFolderName: "새 폴더 이름",
  renameFieldLabel: (name: string) => `${name} 이름 바꾸기`,
  defaultDocumentBase: "새 문서",
  defaultFolderName: "새 폴더",
  // 이름 오류
  nameEmpty: "이름을 입력해 주세요.",
  nameConflict: "같은 이름의 폴더가 이미 있습니다.",
  nameSlash: "이름에 / 기호는 쓸 수 없습니다.",
  nameForbidden: "쓸 수 없는 문자가 들어 있습니다.",
  nameTooLong: "이름은 200자까지 쓸 수 있습니다.",
  documentFormat: (formats: string) => `${formats} 형식만 만들 수 있습니다.`,
  formatLocked: "내용이 있는 문서의 형식은 바꿀 수 없습니다.",
  // 폴더 지우기
  deleteConfirm: {
    title: (name: string) => `"${name}" 폴더를 지울까요?`,
    body: "폴더가 바로 지워집니다. 화면에서 되돌릴 수 없습니다.",
    cancel: "취소",
    confirm: "폴더 지우기",
  },
  deleteRefused: {
    title: "폴더를 지울 수 없습니다",
    body: (folders: number, documents: number) => {
      const parts = [folders > 0 ? `하위 폴더 ${folders}개` : null, documents > 0 ? `문서 ${documents}개` : null].filter(Boolean);
      return `${parts.join("와 ")}가 있습니다. 모두 옮기거나 지운 뒤 다시 시도해 주세요.`;
    },
    ok: "확인",
  },
  // 옮기기
  move: {
    title: (name: string) => `옮길 폴더 고르기 · ${name}`,
    documentNotice: "열람 범위는 바뀌지 않습니다.",
    cancel: "취소",
    confirm: "여기로 옮기기",
    inside: "이 폴더 안으로는 옮길 수 없습니다.",
    current: "지금 있는 폴더입니다.",
    forbidden: "옮길 권한이 없는 폴더입니다.",
  },
  // 작업 실패 첫 줄(둘째 줄은 lib/api/failure.ts의 retryHint)
  failed: {
    createFolder: "폴더를 만들지 못했습니다.",
    rename: "이름을 바꾸지 못했습니다.",
    move: "옮기지 못했습니다.",
    remove: "폴더를 지우지 못했습니다.",
    createDocument: "문서를 만들지 못했습니다.",
  },
  forbiddenAction: "이 계정에는 이 작업을 할 권한이 없습니다.",
  // 알림(polite)
  announce: {
    opened: (name: string) => `${name} 폴더를 열었습니다.`,
    created: (name: string) => `${name} 폴더를 만들었습니다.`,
    renamed: (name: string) => `이름을 ${name}(으)로 바꾸었습니다.`,
    moved: (name: string, target: string) => `${name} 폴더를 ${target} 안으로 옮겼습니다.`,
    removed: (name: string) => `${name} 폴더를 지웠습니다.`,
    documentCreated: (name: string) => `${name} 문서를 만들었습니다. 저장 전 상태입니다.`,
  },
} as const;

/** 새 문서 메뉴 항목의 편집 등급 한 줄(세부 확정 9). 지금 만들 수 있는 등급은 원문 편집뿐이다. */
export const EDIT_GRADE_LINE: Partial<Record<FormatItem["edit_grade"], string>> = { SOURCE_TEXT: "원문 편집" };

/** 새로 만들 수 있는 형식: 편집기가 구현된 등급만(백엔드 `capabilities.EDITABLE_GRADES`와 같다). 목록은 형식 표 API에서 온다. */
export const CREATABLE_GRADES: readonly FormatItem["edit_grade"][] = ["SOURCE_TEXT"];
