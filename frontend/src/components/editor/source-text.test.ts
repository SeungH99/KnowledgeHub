import { EditorState } from "@codemirror/state";
import { describe, expect, it } from "vitest";
import { closeSource, detectSeparator, openSource, sourceExtensions } from "./source-text";

// 편집기가 원문을 열고 그대로 돌려주는 왕복(확장 D47, KH-F13 5항 "열고 저장해도 바이트가 같다").
// 실제 CodeMirror 상태를 거쳐야 줄바꿈 정규화를 잡으므로 상태를 만들어 sliceDoc으로 꺼낸다.
function roundTrip(raw: string): string {
  const { text, shape } = openSource(raw);
  const state = EditorState.create({ doc: text, extensions: sourceExtensions(shape) });
  return closeSource(state.sliceDoc(0, state.doc.length), shape);
}

const WITH_TABLE_FOOTNOTE_HTML = ["# 구매 용어집", "", "| 항목 | 담당 |", "| --- | --- |", "| 수량 확인 | 요청 부서 |", "", "승인 절차를 따릅니다.[^1]", "", "<div class=\"note\" onclick=\"x()\">원문 HTML 조각</div>", "", "[^1]: 구매 승인 절차 4쪽.", ""];

describe("opening and closing a source file gives the same text back", () => {
  it.each([
    ["LF with a trailing newline", WITH_TABLE_FOOTNOTE_HTML.join("\n")],
    ["LF without a trailing newline", WITH_TABLE_FOOTNOTE_HTML.join("\n").replace(/\n$/, "")],
    ["CRLF with a trailing newline", WITH_TABLE_FOOTNOTE_HTML.join("\r\n")],
    ["CRLF without a trailing newline", WITH_TABLE_FOOTNOTE_HTML.join("\r\n").replace(/\r\n$/, "")],
    ["a BOM before LF text", "\u{feff}" + WITH_TABLE_FOOTNOTE_HTML.join("\n")],
    ["a BOM before CRLF text", "\u{feff}" + WITH_TABLE_FOOTNOTE_HTML.join("\r\n")],
    ["a lone CR inside LF text", "첫 줄\r\n둘째\n셋째\r넷째\n"],
    ["old Mac CR line breaks", "하나\r둘\r셋"],
    ["mixed endings, mostly CRLF", "a\r\nb\nc\r\nd\r\n"],
    ["mixed endings, mostly LF", "a\nb\r\nc\nd\n"],
    ["only blank lines", "\n\n\n"],
    ["empty text", ""],
    ["only a BOM", "\u{feff}"],
    ["tabs and trailing spaces", "\t들여쓰기  \n  끝 공백  \n"],
  ])("%s", (_name, raw) => {
    expect(roundTrip(raw)).toBe(raw);
  });
});

describe("what the editor shows", () => {
  it("keeps the BOM out of the editing text and puts it back on the way out", () => {
    const { text, shape } = openSource("\u{feff}가나다");
    expect(text).toBe("가나다");
    expect(closeSource("가나다!", shape)).toBe("\u{feff}가나다!");
  });

  it("does not add a BOM that the file did not have", () => {
    const { text, shape } = openSource("가나다");
    expect(closeSource(text, shape)).toBe("가나다");
  });

  it("detects the separator the file uses and makes Enter insert it", () => {
    expect(detectSeparator("a\r\nb\r\n")).toBe("\r\n");
    expect(detectSeparator("a\nb\n")).toBe("\n");
    expect(detectSeparator("a\rb\rc")).toBe("\r");
    expect(detectSeparator("한 줄")).toBe("\n");
    const { text, shape } = openSource("a\r\nb");
    const state = EditorState.create({ doc: text, extensions: sourceExtensions(shape) });
    expect(state.lineBreak).toBe("\r\n");
    expect(state.doc.lines).toBe(2);
    const typed = state.update({ changes: { from: 1, insert: state.lineBreak } }).state;
    expect(typed.sliceDoc(0, typed.doc.length)).toBe("a\r\n\r\nb");
  });

  it("counts a lone CR in an LF file as part of its line instead of a new line", () => {
    const { text, shape } = openSource("a\rb\nc");
    const state = EditorState.create({ doc: text, extensions: sourceExtensions(shape) });
    expect(state.doc.lines).toBe(2);
  });
});
