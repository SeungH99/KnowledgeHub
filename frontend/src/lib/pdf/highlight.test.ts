import { describe, expect, it } from "vitest";
import { bboxFromLocator, highlightRect } from "./highlight";

// 백엔드 bbox(library/formats/pdf.py): 단위 pt, 쪽 왼쪽 위가 원점이고 y는 아래로 늘어난다(pdfplumber top/bottom). 회전은 쪽 자체의 회전이 이미 반영돼 있다.
// A4 세로 595.3 x 841.9pt. 화면 좌표 변환은 곱하기뿐이고 PDF 사용자 공간(왼쪽 아래 원점)처럼 뒤집지 않는다.
const BBOX = { x0: 56, y0: 100, x1: 300, y1: 140 };
const PAGE = { width: 595, height: 842 };

describe("highlightRect (PDF bbox -> 화면 쪽 위 사각형)", () => {
  it("scales a top-left-origin bbox without flipping y", () => {
    expect(highlightRect(BBOX, { ...PAGE, scale: 1 })).toEqual({ left: 56, top: 100, width: 244, height: 40 });
    expect(highlightRect(BBOX, { ...PAGE, scale: 1.5 })).toEqual({ left: 84, top: 150, width: 366, height: 60 });
  });

  it("rotates 90 degrees clockwise: the page's top-left corner moves to the top-right", () => {
    // 90도 시계 방향이면 화면 쪽은 842 x 595(자연 크기 x scale)다. 점 (x, y)는 (height - y, x)로 간다.
    expect(highlightRect(BBOX, { ...PAGE, scale: 1, rotation: 90 })).toEqual({ left: 702, top: 56, width: 40, height: 244 });
  });

  it("rotates 180 degrees: both axes flip", () => {
    expect(highlightRect(BBOX, { ...PAGE, scale: 1, rotation: 180 })).toEqual({ left: 295, top: 702, width: 244, height: 40 });
  });

  it("rotates 270 degrees clockwise: the page's top-left corner moves to the bottom-left", () => {
    // 점 (x, y)는 (y, width - x)로 간다.
    expect(highlightRect(BBOX, { ...PAGE, scale: 2, rotation: 270 })).toEqual({ left: 200, top: 590, width: 80, height: 488 });
  });

  it("treats 360 and negative rotations like their equivalents", () => {
    expect(highlightRect(BBOX, { ...PAGE, scale: 1, rotation: 360 })).toEqual(highlightRect(BBOX, { ...PAGE, scale: 1 }));
    expect(highlightRect(BBOX, { ...PAGE, scale: 1, rotation: -90 })).toEqual(highlightRect(BBOX, { ...PAGE, scale: 1, rotation: 270 }));
  });

  it("clamps a bbox that sticks out of the page to the page", () => {
    expect(highlightRect({ x0: -5, y0: 830, x1: 600, y1: 850 }, { ...PAGE, scale: 1 })).toEqual({ left: 0, top: 830, width: 595, height: 12 });
  });
});

describe("bboxFromLocator", () => {
  it("reads the four numbers of a page locator", () => {
    expect(bboxFromLocator({ kind: "page", page: 2, para: 1, bbox: { x0: 1, y0: 2, x1: 3, y1: 4 } })).toEqual({ x0: 1, y0: 2, x1: 3, y1: 4 });
  });

  it("returns null for a page locator without bbox, other kinds and malformed values", () => {
    expect(bboxFromLocator({ kind: "page", page: 2, para: 1 })).toBeNull();
    expect(bboxFromLocator({ kind: "line", start: 1, end: 2 })).toBeNull();
    expect(bboxFromLocator({ kind: "page", page: 2, para: 1, bbox: { x0: "1", y0: 2, x1: 3, y1: 4 } })).toBeNull();
    expect(bboxFromLocator({ kind: "page", page: 2, para: 1, bbox: { x0: 5, y0: 2, x1: 3, y1: 4 } })).toBeNull();
    expect(bboxFromLocator(null)).toBeNull();
  });
});
