import { describe, expect, it } from "vitest";
import { anchorOf } from "@/lib/locator";
import { CITED_ATTRIBUTE, frameDocument, markCited } from "./cited-frame";

// 저장 HTML은 블록마다 요소 하나와 data-loc 앵커(정렬 JSON, 속성 값은 HTML 이스케이프)다(백엔드 library/formats/blocks.py).
const attr = (locator: object) => anchorOf(locator).replace(/"/g, "&quot;");
const HEADING = { kind: "heading", path: ["3. 거래처 등록"], para: 1 };
const BODY = { kind: "heading", path: ["3. 거래처 등록"], para: 2 };
const OTHER = { kind: "heading", path: ["4. 평가"], para: 1 };
const STORED = `<h1 data-loc="${attr(HEADING)}">3. 거래처 등록</h1><p data-loc="${attr(BODY)}">신규 거래처는 서류를 낸다.</p><p data-loc="${attr(OTHER)}">평가는 분기마다 한다.</p>`;
const parse = (html: string) => new DOMParser().parseFromString(html, "text/html");

describe("markCited (인용한 위치의 요소만 표시)", () => {
  it("marks every element whose data-loc is a cited location and returns the first one in document order", () => {
    const doc = parse(frameDocument(STORED));

    const first = markCited(doc, [BODY, HEADING]);

    expect(first?.textContent).toBe("3. 거래처 등록");
    expect(Array.from(doc.querySelectorAll(`[${CITED_ATTRIBUTE}]`)).map((node) => node.textContent)).toEqual(["3. 거래처 등록", "신규 거래처는 서류를 낸다."]);
  });

  it("matches whatever the key order of the cited location is", () => {
    const doc = parse(frameDocument(STORED));
    markCited(doc, [{ para: 1, path: ["4. 평가"], kind: "heading" }]);
    expect(doc.querySelector(`[${CITED_ATTRIBUTE}]`)?.textContent).toBe("평가는 분기마다 한다.");
  });

  it("marks nothing for no cited location or one that is not in the document (zero highlights)", () => {
    const doc = parse(frameDocument(STORED));
    expect(markCited(doc, [])).toBeNull();
    expect(markCited(doc, [{ kind: "heading", path: ["없는 절"], para: 1 }])).toBeNull();
    expect(doc.querySelectorAll(`[${CITED_ATTRIBUTE}]`)).toHaveLength(0);
  });

  it("ignores an element whose data-loc cannot be read instead of failing", () => {
    const doc = parse(frameDocument(`<p data-loc="not json">깨진 앵커</p>${STORED}`));
    expect(markCited(doc, [HEADING])?.textContent).toBe("3. 거래처 등록");
  });
});

describe("frameDocument (srcdoc)", () => {
  it("wraps the stored fragment in a document with Korean text, readable styling and the one citation highlight style: passage face + 1px marker border", () => {
    const html = frameDocument("<p>본문</p>");
    expect(html).toContain("<!doctype html>");
    expect(html).toContain('lang="ko"');
    expect(html).toContain("<p>본문</p>");
    expect(html).toContain(`[${CITED_ATTRIBUTE}]`);
    expect(html).toContain("#eff6ff");
    expect(html).toMatch(/outline:\s*1px solid #2563eb/);
  });

  it("never adds a script or a base url of its own", () => {
    const html = frameDocument("<p>본문</p>");
    expect(html).not.toMatch(/<script/i);
    expect(html).not.toMatch(/<base/i);
  });
});
