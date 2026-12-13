import DOMPurify from "dompurify";
import MarkdownIt from "markdown-it";
import { ALLOWED_ATTRIBUTES, ALLOWED_TAGS, ALLOWED_URL_SCHEMES, DROP_WITH_CONTENT_TAGS } from "./sanitize-allowlist";

// 편집기 미리보기(KH-S09, DR39, 확장 D47): 저장본은 원문 그대로이고 미리보기만 정화한다. 브라우저에서 그린다(서버 왕복 없음).
// 마크다운은 백엔드 파서(library/formats/md.py)와 같은 규칙 `commonmark` 프리셋 + 표다. 각주는 그 파서에 규칙이 없어 글자 그대로 보인다.
// 정화는 백엔드 nh3와 같은 허용 목록(sanitize-allowlist.ts)을 DOMPurify에 준다. 결과는 스크립트 없는 샌드박스 iframe(srcdoc)에만 들어간다.

const markdown = new MarkdownIt("commonmark").enable("table");

const SCHEMES = new RegExp(`^(?:${ALLOWED_URL_SCHEMES.join("|")}):`, "i");
const CONFIG = {
  ALLOWED_TAGS: [...ALLOWED_TAGS],
  ALLOWED_ATTR: [...new Set(Object.values(ALLOWED_ATTRIBUTES).flat())],
  ALLOWED_URI_REGEXP: SCHEMES,
  // data-loc의 값은 주소가 아니다. 주소 검사에서 뺀다(그러지 않으면 값이 http로 시작하지 않아 속성이 지워진다).
  ADD_URI_SAFE_ATTR: ["data-loc"],
  ALLOW_DATA_ATTR: false,
  ALLOW_ARIA_ATTR: false,
  FORBID_CONTENTS: [...DROP_WITH_CONTENT_TAGS],
  KEEP_CONTENT: true,
};

let purifier: ReturnType<typeof DOMPurify> | null = null;
function sanitizer() {
  if (purifier) return purifier;
  purifier = DOMPurify(window);
  // nh3의 속성 허용 표를 그대로 쓴다: href는 a에만, data-loc은 어디나. 링크는 새 창, rel="noopener noreferrer"다.
  purifier.addHook("afterSanitizeAttributes", (node) => {
    for (const attribute of Array.from(node.attributes ?? [])) {
      const allowed = [...(ALLOWED_ATTRIBUTES[node.localName] ?? []), ...(ALLOWED_ATTRIBUTES["*"] ?? [])];
      if (!allowed.includes(attribute.name)) node.removeAttribute(attribute.name);
    }
    if (node.localName === "a") {
      node.setAttribute("target", "_blank");
      node.setAttribute("rel", "noopener noreferrer");
    }
  });
  return purifier;
}

const escapeHtml = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** 원문을 미리보기용 정화 HTML 조각으로 바꾼다. 마크다운이 아닌 형식은 글자 그대로(이스케이프) 한 덩어리다. */
export function renderPreview(format: string, source: string): string {
  const text = source.startsWith("\u{feff}") ? source.slice(1) : source;
  if (format !== "md") return `<pre>${escapeHtml(text)}</pre>`;
  return String(sanitizer().sanitize(markdown.render(text), CONFIG));
}
