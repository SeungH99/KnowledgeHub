// 형식 표(GET formats/)의 편집 등급 -> 편집기 종류. 새 편집기(HTML 원문, Tiptap 서식, 표)는 여기 한 줄과 화면의 본문 한 칸을 더한다.
// 이 이슈는 원문 평문 편집기(마크다운·텍스트, SOURCE_TEXT)만이다. 알 수 없는 등급(UPLOAD_ONLY 포함)은 편집기가 없다.

export type EditorKind = "source";

const KINDS: Record<string, EditorKind> = { SOURCE_TEXT: "source" };

export function editorKind(grade: string): EditorKind | null {
  return KINDS[grade] ?? null;
}
