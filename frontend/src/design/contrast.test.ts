import { describe, expect, it } from "vitest";
import tokens from "./tokens.json";
import { contrastRatio, resolveColorTokens } from "./contrast";
import type { DesignTokens } from "./theme";

// Design/ds/project/components/ColorContrast 카드(대비표)와 tokens.json 사용 설명에 적힌 쌍이다.
// DS 값(문서에 적힌 소수 둘째 자리)이 토큰에서 다시 계산한 값과 같아야 하고, 기준(DR23)을 채우거나 "미달: 쓰지 않는다"로 남아 있어야 한다.
const colors = resolveColorTokens(tokens as DesignTokens);
const color = (name: string) => {
  const value = colors.get(name);
  if (value === undefined) throw new Error(`unknown token ${name}`);
  return value;
};

type Criterion = "body" | "secondary" | "non-text";
const minimum: Record<Criterion, number> = { body: 7, secondary: 4.5, "non-text": 3 };

// [앞(글자 또는 테두리), 바탕, DS가 적은 대비, 기준]
const passing: [string, string, number, Criterion][] = [
  ["text", "surface", 14.63, "body"],
  ["text", "background", 13.98, "body"],
  ["text", "surface-muted", 12.64, "body"],
  ["text", "citation-passage", 13.44, "body"],
  ["text", "info-bg", 13.35, "body"],
  ["surface", "text", 14.63, "body"], // 레일 툴팁 text 면 + surface 글자
  ["text-secondary", "surface", 7.58, "secondary"],
  ["text-secondary", "background", 7.24, "secondary"],
  ["text-secondary", "surface-muted", 6.55, "secondary"],
  ["text-secondary", "info-bg", 6.92, "secondary"],
  ["text-muted", "surface", 4.76, "secondary"],
  ["text-muted", "background", 4.55, "secondary"],
  ["on-primary", "primary", 5.17, "secondary"],
  ["on-primary", "primary-hover", 6.7, "secondary"],
  ["on-primary", "citation-marker", 5.17, "secondary"],
  ["on-slate", "slate", 7.58, "secondary"],
  ["citation-marker-idle-text", "citation-marker-idle-bg", 6.16, "secondary"],
  ["evidence-only-text", "evidence-only-bg", 6.37, "secondary"],
  ["withheld-text", "withheld-bg", 9.45, "secondary"],
  ["danger-text", "danger-bg", 5.3, "secondary"],
  ["danger-text", "surface", 6.47, "secondary"],
  ["danger", "surface", 4.83, "secondary"],
  ["info-text", "info-bg", 9.45, "secondary"],
  ["primary", "info-bg", 4.72, "secondary"],
  ["primary-hover", "info-bg", 6.12, "secondary"],
  ["success", "surface", 5.02, "secondary"],
  ["success", "background", 4.79, "secondary"],
  ["border-control", "surface", 4.76, "non-text"],
  ["border-control", "background", 4.55, "non-text"],
  ["border-control", "surface-muted", 4.11, "non-text"],
  ["citation-marker-idle-border", "surface", 5.17, "non-text"],
  ["citation-marker-idle-border", "background", 4.94, "non-text"],
  ["citation-marker-idle-border", "citation-marker-idle-bg", 4.75, "non-text"],
  ["citation-marker", "background", 4.94, "non-text"],
  ["focus", "surface", 5.17, "non-text"],
  ["focus", "surface-muted", 4.46, "non-text"],
  ["slate", "surface", 7.58, "non-text"],
  ["slate", "surface-muted", 6.55, "non-text"],
];

describe("DS contrast table recomputed from tokens.json (DR23: 7:1 body, 4.5:1 secondary, 3:1 non-text)", () => {
  it.each(passing)("%s on %s is %s:1 and meets the %s criterion", (foreground, background, documented, criterion) => {
    const ratio = contrastRatio(color(foreground), color(background));

    expect(ratio.toFixed(2), `${foreground} / ${background}`).toBe(documented.toFixed(2));
    expect(ratio).toBeGreaterThanOrEqual(minimum[criterion]);
  });

  // DS가 "미달: 이 면에 쓰지 않는다"로 남긴 쌍이다. 값이 올라 기준을 넘으면 DS 문서도 고쳐야 하므로 여기서 걸린다.
  it.each([
    ["text-muted", "surface-muted", 4.11, 4.5],
    ["text-muted", "withheld-bg", 4.34, 4.5],
  ])("%s on %s stays %s:1, below %s, so the DS keeps it out of that surface", (foreground, background, documented, bar) => {
    const ratio = contrastRatio(color(foreground), color(background));

    expect(ratio.toFixed(2)).toBe(documented.toFixed(2));
    expect(ratio).toBeLessThan(bar);
  });

  // 면 색만으로는 현재·선택을 알리지 못하므로 DS가 굵기 600 + border-control 1px을 더한다.
  it.each([
    ["surface-muted", "surface", 1.16],
    ["citation-pdf-highlight", "surface", 1.22],
    ["border", "surface", 1.23],
  ])("%s on %s is only %s:1, so it never carries meaning alone", (foreground, background, documented) => {
    const ratio = contrastRatio(color(foreground), color(background));

    expect(ratio.toFixed(2)).toBe(documented.toFixed(2));
    expect(ratio).toBeLessThan(3);
  });
});

describe("contrastRatio", () => {
  it("is 21:1 for black on white and 1:1 for a color on itself", () => {
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(contrastRatio("#2563eb", "#2563eb")).toBeCloseTo(1, 5);
  });

  it("does not depend on which color is the foreground", () => {
    expect(contrastRatio("#1e293b", "#ffffff")).toBe(contrastRatio("#ffffff", "#1e293b"));
  });

  it("rejects colors that are not 6-digit hex (the table never uses rgba)", () => {
    expect(() => contrastRatio("rgba(15, 23, 42, 0.4)", "#ffffff")).toThrow(/hex/i);
  });
});
