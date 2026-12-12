import { describe, expect, it } from "vitest";
import { PDF_MIN_SCALE, pageScale } from "./scale";

// 쪽 배율(CSS px / pt). 너비에 맞추되 읽을 수 있는 아래한도 밑으로는 내려가지 않는다(좁은 패널에서 10pt 글자가 5px가 되던 문제).
describe("pageScale", () => {
  it("fits the width when that is already readable", () => {
    expect(pageScale({ fitWidth: 848, naturalWidth: 595, minScale: PDF_MIN_SCALE })).toBeCloseTo(848 / 595, 5);
  });

  it("never goes below the minimum, so a 400px panel shows a 10pt line at 12.5px instead of 5px", () => {
    expect(PDF_MIN_SCALE).toBe(1.25);
    expect(pageScale({ fitWidth: 350, naturalWidth: 595, minScale: PDF_MIN_SCALE })).toBe(1.25);
    expect(pageScale({ fitWidth: 330, naturalWidth: 595, minScale: PDF_MIN_SCALE })).toBe(1.25);
  });

  it("is a plain fit when no minimum is given and guards a zero width", () => {
    expect(pageScale({ fitWidth: 297.5, naturalWidth: 595 })).toBeCloseTo(0.5, 5);
    expect(pageScale({ fitWidth: 0, naturalWidth: 595 })).toBeGreaterThan(0);
  });
});
