import { anchorOf, isLocator, type Locator } from "@/lib/locator";

// 열람 전용 문서 화면(KH-S10)의 html 뷰어: 서버가 색인 때 저장한 정화 HTML을 격리 iframe(`sandbox="allow-same-origin"`, 스크립트 없음)에 넣는다.
// iframe 안에는 스크립트가 없으므로 이동과 강조는 같은 출처인 부모가 `contentDocument`로 한다. 인용한 위치(`data-loc` 앵커)의 요소에 속성만 달고
// 모양은 srcdoc의 스타일 한 줄이 맡는다(강조는 모든 형식 `citation-passage` 면 + 1px `citation-marker` 테두리, 세부 확정 7).

export const CITED_ATTRIBUTE = "data-cited";

// 토큰 값(tokens.css): citation-passage #eff6ff, citation-marker #2563eb, text #1e293b, border #e2e8f0. iframe은 부모 CSS를 물려받지 않아 값을 여기 둔다.
const STYLE = `
  :root { color-scheme: light; }
  body { margin: 0; padding: 24px; font-family: "Noto Sans KR", system-ui, sans-serif; font-size: 16px; line-height: 1.75; color: #1e293b; background: #ffffff; overflow-wrap: anywhere; }
  h1, h2, h3, h4, h5, h6 { margin: 1.4em 0 0.5em; line-height: 1.35; }
  h1:first-child { margin-top: 0; }
  p, ul, ol, pre, table { margin: 0 0 1em; }
  pre { padding: 12px 16px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; white-space: pre-wrap; font-family: D2Coding, "Noto Sans KR", monospace; font-size: 14px; }
  table { border-collapse: collapse; }
  th, td { padding: 6px 10px; border: 1px solid #e2e8f0; text-align: left; vertical-align: top; }
  a { color: #1d4ed8; }
  [${CITED_ATTRIBUTE}] { background: #eff6ff; outline: 1px solid #2563eb; outline-offset: 2px; }
`;

/** srcdoc에 넣을 문서. 저장 HTML 조각을 그대로 담고 스크립트도 base도 더하지 않는다. */
export function frameDocument(stored: string): string {
  return `<!doctype html><html lang="ko"><head><meta charset="utf-8"><style>${STYLE}</style></head><body>${stored}</body></html>`;
}

/**
 * 인용한 위치와 같은 `data-loc`의 요소마다 표시를 달고 문서 순서로 첫 요소를 돌려준다(없으면 null, 강조 0).
 * 앵커는 정렬 JSON 문자열이지만 파이썬·JS의 표기 차이(부동소수 등)에 기대지 않으려고 읽어서 다시 정렬한 값으로 견준다.
 */
export function markCited(doc: Document, locators: readonly Locator[]): HTMLElement | null {
  if (locators.length === 0) return null;
  const wanted = new Set(locators.map((locator) => anchorOf(locator)));
  let first: HTMLElement | null = null;
  for (const element of Array.from(doc.querySelectorAll<HTMLElement>("[data-loc]"))) {
    let parsed: unknown;
    try {
      parsed = JSON.parse(element.getAttribute("data-loc") ?? "");
    } catch {
      continue;
    }
    if (!isLocator(parsed) || !wanted.has(anchorOf(parsed))) continue;
    element.setAttribute(CITED_ATTRIBUTE, "");
    first ??= element;
  }
  return first;
}
