// 미리보기 정화 허용 목록. 백엔드 저장 HTML 정화(backend/library/formats/sanitize.py, nh3)의 값과 같아야 하고
// preview.test.ts가 그 파이썬 파일을 읽어 견준다. 한쪽을 바꾸면 다른 쪽과 시험을 함께 고친다(시스템 아키텍처 3.5절, 확장 D32).
// 허용: 제목, 문단, 목록, 표, 강조, 코드, 줄바꿈, http·https·mailto 링크, data-loc 속성. 상대 주소 링크는 막는다.

export const ALLOWED_TAGS: readonly string[] = [
  "h1", "h2", "h3", "h4", "h5", "h6",
  "p", "br",
  "ul", "ol", "li",
  "table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption",
  "strong", "em", "b", "i",
  "code", "pre",
  "a",
]; // prettier-ignore

/** 태그별 허용 속성. "*"는 모든 허용 태그다. `rel`과 `target`은 정화가 직접 붙인다. */
export const ALLOWED_ATTRIBUTES: Readonly<Record<string, readonly string[]>> = { a: ["href"], "*": ["data-loc"] };

export const ALLOWED_URL_SCHEMES: readonly string[] = ["http", "https", "mailto"];

/** 태그만 벗기지 않고 안의 내용까지 버리는 태그. */
export const DROP_WITH_CONTENT_TAGS: readonly string[] = ["script", "style", "iframe", "noscript", "object", "embed", "template"];
