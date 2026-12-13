import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { ALLOWED_ATTRIBUTES, ALLOWED_TAGS, ALLOWED_URL_SCHEMES, DROP_WITH_CONTENT_TAGS } from "./sanitize-allowlist";
import { renderPreview } from "./preview";

// 미리보기 정화 허용 목록은 백엔드 저장 HTML 정화(library/formats/sanitize.py, nh3)와 같아야 한다(확장 D32, D47).
// 파이썬 파일의 값을 직접 읽어 견주므로 한쪽만 바꾸면 이 시험이 깨진다.
const python = readFileSync(resolve(process.cwd(), "../backend/library/formats/sanitize.py"), "utf8");

function pythonStrings(name: string): string[] {
  const start = python.indexOf(`${name} = `);
  expect(start, `${name} in sanitize.py`).toBeGreaterThanOrEqual(0);
  const end = python.indexOf("\n)", start);
  const close = python.indexOf("}", start);
  const block = python.slice(start, Math.min(...[end, close].filter((index) => index > start)) + 1);
  return [...block.matchAll(/"([^"]+)"/g)].map((match) => match[1]);
}

describe("the preview allowlist is the backend allowlist", () => {
  it("allows the same tags", () => {
    expect([...ALLOWED_TAGS].sort()).toEqual(pythonStrings("ALLOWED_TAGS").sort());
  });

  it("allows the same attributes per tag", () => {
    const start = python.indexOf("ALLOWED_ATTRIBUTES = ");
    const line = python.slice(start, python.indexOf("\n", start));
    const fromPython: Record<string, string[]> = {};
    for (const match of line.matchAll(/"([^"]+)":\s*\{([^}]*)\}/g)) fromPython[match[1]] = [...match[2].matchAll(/"([^"]+)"/g)].map((item) => item[1]).sort();
    const here = Object.fromEntries(Object.entries(ALLOWED_ATTRIBUTES).map(([tag, names]) => [tag, [...names].sort()]));
    expect(here).toEqual(fromPython);
  });

  it("allows the same URL schemes", () => {
    expect([...ALLOWED_URL_SCHEMES].sort()).toEqual(pythonStrings("ALLOWED_URL_SCHEMES").sort());
  });

  it("drops the same tags together with what is inside them", () => {
    expect([...DROP_WITH_CONTENT_TAGS].sort()).toEqual(pythonStrings("DROP_WITH_CONTENT_TAGS").sort());
  });
});

describe("markdown preview (commonmark + table, the backend's markdown-it-py options)", () => {
  it("renders headings, emphasis and a table", () => {
    const html = renderPreview("md", "# 제목\n\n**굵게**\n\n| 항목 | 담당 |\n| --- | --- |\n| 수량 | 요청 부서 |\n");
    expect(html).toContain("<h1>제목</h1>");
    expect(html).toContain("<strong>굵게</strong>");
    expect(html).toContain("<table>");
    expect(html).toContain("<td>요청 부서</td>");
  });

  it("leaves a footnote as the text it is (the backend parser has no footnote rule)", () => {
    const html = renderPreview("md", "승인합니다.[^1]\n\n[^1]: 구매 승인 절차 4쪽.\n");
    expect(html).toContain("[^1]");
  });

  it("keeps an allowed raw HTML fragment and drops what is not allowed", () => {
    const html = renderPreview("md", '<p data-loc="x">안녕</p>\n\n<div onclick="boom()">남는 글</div>\n');
    expect(html).toContain('<p data-loc="x">안녕</p>');
    expect(html).not.toContain("<div");
    expect(html).not.toContain("onclick");
    expect(html).toContain("남는 글");
  });

  it("drops script, style, iframe and the like together with their content", () => {
    const html = renderPreview("md", "앞\n\n<script>alert(1)</script>\n\n<style>p{color:red}</style>\n\n<iframe src=\"https://example.com\">안쪽 글</iframe>\n\n뒤\n");
    expect(html).not.toMatch(/script|alert|color:red|iframe|안쪽 글/);
    expect(html).toContain("앞");
    expect(html).toContain("뒤");
  });

  it("removes event handlers, style attributes and images", () => {
    const html = renderPreview("md", '<b style="color:red" onmouseover="x()">굵은</b> ![그림](https://example.com/a.png)\n');
    expect(html).toContain("<b>굵은</b>");
    expect(html).not.toMatch(/style|onmouseover|<img/);
  });

  it("keeps http, https and mailto links, opens them in a new window with rel noopener noreferrer", () => {
    const html = renderPreview("md", "[a](https://example.com/a) [b](http://example.com/b) [c](mailto:kim@example.com)\n");
    for (const href of ["https://example.com/a", "http://example.com/b", "mailto:kim@example.com"]) expect(html).toContain(`href="${href}"`);
    expect(html.match(/target="_blank"/g)).toHaveLength(3);
    expect(html.match(/rel="noopener noreferrer"/g)).toHaveLength(3);
  });

  it("drops javascript, data and relative links but keeps the link text", () => {
    const html = renderPreview("md", '[js](javascript:alert(1)) [rel](/etc/passwd) [proto](//example.com/x) <a href="data:text/html,x">raw</a> <a href="JaVaScRiPt:alert(1)">mixed</a>\n');
    // 마크다운이 거절한 링크는 글자로 남는다(해롭지 않다). 중요한 것은 어떤 href도 위험한 주소를 갖지 않는 것이다.
    expect(html).not.toMatch(/href="(?:javascript|data|vbscript|\/)/i);
    expect(html).not.toMatch(/href=""/);
    for (const text of ["js", "rel", "proto", "raw", "mixed"]) expect(html).toContain(text);
  });

  it("strips comments", () => {
    expect(renderPreview("md", "앞 <!-- 숨김 --> 뒤\n")).not.toContain("숨김");
  });

  it("ignores a leading BOM", () => {
    expect(renderPreview("md", "\u{feff}# 제목\n")).toContain("<h1>제목</h1>");
  });
});

describe("text preview", () => {
  it("shows the text as it is, escaped, in one preformatted block", () => {
    const html = renderPreview("txt", "<script>alert(1)</script>\n  들여쓰기 & 끝\n");
    expect(html).toBe("<pre>&lt;script&gt;alert(1)&lt;/script&gt;\n  들여쓰기 &amp; 끝\n</pre>");
  });

  it("falls back to the text preview for any format that is not markdown", () => {
    expect(renderPreview("csv", "a,b")).toBe("<pre>a,b</pre>");
  });
});
